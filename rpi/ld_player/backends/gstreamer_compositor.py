"""Dual-pipeline GStreamer 1.0 LaserDisc player + live MSX compositor backend.

Pipeline 1 (LD Player):
    filesrc -> decodebin -> video -> videoconvert -> videoscale -> RGBA -> textoverlay -> appsink
                         -> audio -> audioconvert -> audiopanorama -> volume -> audio_sink

Pipeline 2 (Live MSX + Compositor):
    appsrc (latest LD frame or black) -> [glupload -> glcolorconvert] -> mixer sink_0 (z=0)
    MSX capture (v4l2src / videotestsrc) -> [glupload -> glcolorconvert -> glshader keyer] -> mixer sink_1 (z=1)
    mixer -> video_sink

Decoupling via appsink -> appsrc guarantees pausing, seeking, or stopping the
LaserDisc never freezes or interrupts the live MSX screen.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from .base import LDPlayerBackend

log = logging.getLogger(__name__)

# GLSL fragment shader for black-key superimposing MSX video over LD video.
MSX_KEY_FRAGMENT_SHADER = """
#version 100
#ifdef GL_ES
precision mediump float;
#endif
varying vec2 v_texcoord;
uniform sampler2D tex;
uniform float u_key_enable;
uniform float u_threshold;
void main() {
    vec4 c = texture2D(tex, v_texcoord);
    float luma = dot(c.rgb, vec3(0.299, 0.587, 0.114));
    float a = mix(1.0, smoothstep(u_threshold, u_threshold + 0.04, luma), u_key_enable);
    gl_FragColor = vec4(c.rgb, c.a * a);
}
"""


def _request_pad(element, name: str):
    if hasattr(element, "request_pad_simple"):
        return element.request_pad_simple(name)
    return element.get_request_pad(name)


class GStreamerCompositorBackend(LDPlayerBackend):
    """Plays an LD video file and composites a live MSX capture source over it."""

    def __init__(
        self,
        video_path: str | Path,
        capture: str = "none",
        width: int = 720,
        height: int = 480,
        fps: float = 29.97,
        output_fps: int = 30,
        key_threshold: float = 0.08,
        use_gl: bool = True,
        video_sink: str | None = None,
        audio_sink: str | None = None,
    ) -> None:
        self.video_path = str(video_path)
        self.capture = capture
        self.width = width
        self.height = height
        self.fps = fps
        self.output_fps = output_fps
        self.key_threshold = key_threshold
        self.use_gl = use_gl
        self.video_sink_name = video_sink or ("glimagesink" if use_gl else "autovideosink")
        self.audio_sink_name = audio_sink or "autoaudiosink"

        self.errors: list[str] = []
        self._lock = threading.Lock()
        self._frame_size = width * height * 4
        self._black_frame = b"\x00\x00\x00\xff" * (width * height)
        self._latest_ld_frame: bytes = self._black_frame
        self._parked = True
        self._last_frame_num = 0
        self._current_rate = 1.0
        self._video_mode = 1
        self._osd_enabled = False

        self._gst = None
        self._ld_pipeline = None
        self._comp_pipeline = None
        self._osd = None
        self._pan = None
        self._vol = None
        self._ld_src = None
        self._ld_pad = None
        self._msx_pad = None
        self._msx_key = None

        self._stop_pusher = threading.Event()
        self._pusher_thread: threading.Thread | None = None

    def start(self) -> None:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        Gst.init(None)
        self._gst = Gst

        self._build_ld_pipeline(Gst)
        self._build_compositor_pipeline(Gst)

        # Start compositor first so MSX video is live immediately
        self._comp_pipeline.set_state(Gst.State.PLAYING)
        ret, _, _ = self._comp_pipeline.get_state(5 * Gst.SECOND)
        if ret == Gst.StateChangeReturn.FAILURE:
            self._drain_bus_errors(self._comp_pipeline, "compositor")
            raise RuntimeError(f"Failed to start compositor pipeline: {self.errors}")

        # Preroll LD pipeline to PAUSED (Still on frame 0)
        self._ld_pipeline.set_state(Gst.State.PAUSED)
        ret, _, _ = self._ld_pipeline.get_state(5 * Gst.SECOND)
        if ret == Gst.StateChangeReturn.FAILURE:
            self._drain_bus_errors(self._ld_pipeline, "ld_player")
            raise RuntimeError(f"Failed to preroll LD pipeline: {self.errors}")

        self.set_video_mode(self._video_mode)

        self._stop_pusher.clear()
        self._pusher_thread = threading.Thread(target=self._push_loop, daemon=True)
        self._pusher_thread.start()

    def stop(self) -> None:
        self._stop_pusher.set()
        if self._pusher_thread is not None:
            self._pusher_thread.join(timeout=2.0)
            self._pusher_thread = None

        if self._gst is not None:
            if self._ld_pipeline is not None:
                self._drain_bus_errors(self._ld_pipeline, "ld_player")
                self._ld_pipeline.set_state(self._gst.State.NULL)
            if self._comp_pipeline is not None:
                self._drain_bus_errors(self._comp_pipeline, "compositor")
                self._comp_pipeline.set_state(self._gst.State.NULL)

    def _make(self, Gst, factory: str, name: str | None = None):
        el = Gst.ElementFactory.make(factory, name)
        if el is None:
            raise RuntimeError(f"GStreamer element '{factory}' is not available")
        return el

    def _build_ld_pipeline(self, Gst) -> None:
        pipe = Gst.Pipeline.new("ld_player")
        src = self._make(Gst, "filesrc", "ld_filesrc")
        src.set_property("location", self.video_path)
        dec = self._make(Gst, "decodebin", "ld_decodebin")

        # Video branch
        vq = self._make(Gst, "queue", "ld_vq")
        vconv = self._make(Gst, "videoconvert", "ld_vconv")
        vscale = self._make(Gst, "videoscale", "ld_vscale")
        vcaps = self._make(Gst, "capsfilter", "ld_vcaps")
        vcaps.set_property(
            "caps",
            Gst.Caps.from_string(f"video/x-raw,format=RGBA,width={self.width},height={self.height}"),
        )
        osd = self._make(Gst, "textoverlay", "ld_osd")
        osd.set_property("silent", True)
        osd.set_property("valignment", "top")
        osd.set_property("halignment", "left")
        osd.set_property("font-desc", "Sans Bold 22")
        sink = self._make(Gst, "appsink", "ld_sink")
        sink.set_property("emit-signals", True)
        sink.set_property("max-buffers", 2)
        sink.set_property("drop", True)
        sink.set_property("sync", True)
        sink.connect("new-sample", self._on_ld_sample)

        # Audio branch
        aq = self._make(Gst, "queue", "ld_aq")
        aconv = self._make(Gst, "audioconvert", "ld_aconv")
        pan = self._make(Gst, "audiopanorama", "ld_pan")
        vol = self._make(Gst, "volume", "ld_vol")
        asink = self._make(Gst, self.audio_sink_name, "ld_asink")

        for el in (src, dec, vq, vconv, vscale, vcaps, osd, sink, aq, aconv, pan, vol, asink):
            pipe.add(el)

        src.link(dec)
        vq.link(vconv)
        vconv.link(vscale)
        vscale.link(vcaps)
        vcaps.link(osd)
        osd.link(sink)

        aq.link(aconv)
        aconv.link(pan)
        pan.link(vol)
        vol.link(asink)

        def on_pad_added(_decodebin, pad):
            caps = pad.get_current_caps() or pad.query_caps(None)
            if not caps or caps.get_size() == 0:
                return
            struct_name = caps.get_structure(0).get_name()
            if struct_name.startswith("video/"):
                target = vq.get_static_pad("sink")
            elif struct_name.startswith("audio/"):
                target = aq.get_static_pad("sink")
            else:
                return
            if target and not target.is_linked():
                pad.link(target)

        dec.connect("pad-added", on_pad_added)

        self._ld_pipeline = pipe
        self._osd = osd
        self._pan = pan
        self._vol = vol

    def _build_compositor_pipeline(self, Gst) -> None:
        pipe = Gst.Pipeline.new("msx_compositor")

        ld_src = self._make(Gst, "appsrc", "ld_src")
        ld_src.set_property("is-live", True)
        ld_src.set_property("format", Gst.Format.TIME)
        ld_src.set_property("do-timestamp", True)
        ld_src.set_property(
            "caps",
            Gst.Caps.from_string(
                f"video/x-raw,format=RGBA,width={self.width},height={self.height},framerate={self.output_fps}/1"
            ),
        )
        ld_q = self._make(Gst, "queue", "comp_ld_q")
        pipe.add(ld_src)
        pipe.add(ld_q)
        ld_src.link(ld_q)

        if self.use_gl:
            mix = self._make(Gst, "glvideomixer", "mix")
            mix.set_property("background", "black")
            ld_up = self._make(Gst, "glupload", "ld_glup")
            ld_cc = self._make(Gst, "glcolorconvert", "ld_glcc")
            vsink = self._make(Gst, self.video_sink_name, "vsink")
            for el in (ld_up, ld_cc, mix, vsink):
                pipe.add(el)
            ld_q.link(ld_up)
            ld_up.link(ld_cc)
            ld_pad = _request_pad(mix, "sink_%u")
            ld_pad.set_property("zorder", 0)
            ld_pad.set_property("alpha", 1.0)
            ld_cc.get_static_pad("src").link(ld_pad)
            mix.link(vsink)
        else:
            mix = self._make(Gst, "compositor", "mix")
            mix.set_property("background", "black")
            vconv_out = self._make(Gst, "videoconvert", "out_vconv")
            vsink = self._make(Gst, self.video_sink_name, "vsink")
            for el in (mix, vconv_out, vsink):
                pipe.add(el)
            ld_pad = _request_pad(mix, "sink_%u")
            ld_pad.set_property("zorder", 0)
            ld_pad.set_property("alpha", 1.0)
            ld_q.get_static_pad("src").link(ld_pad)
            mix.link(vconv_out)
            vconv_out.link(vsink)

        self._ld_src = ld_src
        self._ld_pad = ld_pad

        # Optional live MSX capture branch
        if self.capture != "none":
            if self.capture == "test":
                msx_src = self._make(Gst, "videotestsrc", "msx_src")
                msx_src.set_property("is-live", True)
                msx_src.set_property("pattern", "smpte")
            else:
                msx_src = self._make(Gst, "v4l2src", "msx_src")
                msx_src.set_property("device", self.capture)

            msx_q = self._make(Gst, "queue", "msx_q")
            msx_conv = self._make(Gst, "videoconvert", "msx_vconv")
            msx_scale = self._make(Gst, "videoscale", "msx_vscale")
            msx_caps = self._make(Gst, "capsfilter", "msx_caps")
            msx_caps.set_property(
                "caps",
                Gst.Caps.from_string(
                    f"video/x-raw,format=RGBA,width={self.width},height={self.height}"
                ),
            )
            for el in (msx_src, msx_q, msx_conv, msx_scale, msx_caps):
                pipe.add(el)
            msx_src.link(msx_q)
            msx_q.link(msx_conv)
            msx_conv.link(msx_scale)
            msx_scale.link(msx_caps)

            if self.use_gl:
                msx_up = self._make(Gst, "glupload", "msx_glup")
                msx_cc = self._make(Gst, "glcolorconvert", "msx_glcc")
                msx_key = self._make(Gst, "glshader", "msx_key")
                msx_key.set_property("fragment", MSX_KEY_FRAGMENT_SHADER)
                for el in (msx_up, msx_cc, msx_key):
                    pipe.add(el)
                msx_caps.link(msx_up)
                msx_up.link(msx_cc)
                msx_cc.link(msx_key)
                msx_pad = _request_pad(mix, "sink_%u")
                msx_pad.set_property("zorder", 1)
                msx_pad.set_property("alpha", 1.0)
                msx_key.get_static_pad("src").link(msx_pad)
                self._msx_key = msx_key
            else:
                msx_key = self._make(Gst, "alpha", "msx_key")
                msx_key.set_property("method", "custom")
                msx_key.set_property("target-r", 0)
                msx_key.set_property("target-g", 0)
                msx_key.set_property("target-b", 0)
                msx_key.set_property("angle", 15.0)
                msx_key.set_property("black-sensitivity", 128)
                msx_key.set_property("white-sensitivity", 0)
                msx_conv2 = self._make(Gst, "videoconvert", "msx_vconv2")
                pipe.add(msx_key)
                pipe.add(msx_conv2)
                msx_caps.link(msx_conv2)
                msx_conv2.link(msx_key)
                msx_pad = _request_pad(mix, "sink_%u")
                msx_pad.set_property("zorder", 1)
                msx_pad.set_property("alpha", 1.0)
                msx_key.get_static_pad("src").link(msx_pad)
                self._msx_key = msx_key

            self._msx_pad = msx_pad

        self._comp_pipeline = pipe

    def _on_ld_sample(self, sink):
        sample = sink.emit("pull-sample")
        if sample is None:
            return self._gst.FlowReturn.OK
        buf = sample.get_buffer()
        if buf is None:
            return self._gst.FlowReturn.OK
        ok, map_info = buf.map(self._gst.MapFlags.READ)
        if ok:
            try:
                if len(map_info.data) == self._frame_size:
                    with self._lock:
                        self._latest_ld_frame = bytes(map_info.data)
                        if buf.pts != self._gst.CLOCK_TIME_NONE:
                            self._last_frame_num = int((buf.pts / self._gst.SECOND) * self.fps)
            finally:
                buf.unmap(map_info)
        if self._osd_enabled and self._osd is not None:
            self._osd.set_property("text", f"{self._last_frame_num:05d}")
        return self._gst.FlowReturn.OK

    def _push_loop(self) -> None:
        Gst = self._gst
        interval = 1.0 / max(1, self.output_fps)
        while not self._stop_pusher.is_set():
            t0 = time.monotonic()
            with self._lock:
                frame = self._black_frame if self._parked else self._latest_ld_frame
            buf = Gst.Buffer.new_allocate(None, len(frame), None)
            buf.fill(0, frame)
            self._ld_src.emit("push-buffer", buf)
            elapsed = time.monotonic() - t0
            remaining = interval - elapsed
            if remaining > 0:
                self._stop_pusher.wait(remaining)

    def _drain_bus_errors(self, pipeline, label: str) -> None:
        Gst = self._gst
        bus = pipeline.get_bus()
        if bus is None:
            return
        while True:
            msg = bus.pop_filtered(Gst.MessageType.ERROR)
            if msg is None:
                break
            err, debug = msg.parse_error()
            text = f"[{label}] {err.message} ({debug})"
            log.error(text)
            self.errors.append(text)

    def play(self, rate: float = 1.0) -> None:
        Gst = self._gst
        with self._lock:
            self._parked = False
        if rate == 1.0 and self._current_rate == 1.0:
            self._ld_pipeline.set_state(Gst.State.PLAYING)
            return

        cur_ns = int((self.get_current_frame() / self.fps) * Gst.SECOND)
        self._current_rate = rate
        self._ld_pipeline.set_state(Gst.State.PLAYING)
        if rate > 0:
            self._ld_pipeline.seek(
                rate,
                Gst.Format.TIME,
                Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
                Gst.SeekType.SET,
                cur_ns,
                Gst.SeekType.NONE,
                0,
            )
        else:
            self._ld_pipeline.seek(
                rate,
                Gst.Format.TIME,
                Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
                Gst.SeekType.SET,
                0,
                Gst.SeekType.SET,
                cur_ns,
            )

    def pause(self) -> None:
        self._ld_pipeline.set_state(self._gst.State.PAUSED)

    def reject(self) -> None:
        with self._lock:
            self._parked = True
            self._last_frame_num = 0
        self._ld_pipeline.set_state(self._gst.State.PAUSED)
        self._ld_pipeline.seek_simple(
            self._gst.Format.TIME,
            self._gst.SeekFlags.FLUSH | self._gst.SeekFlags.ACCURATE,
            0,
        )

    def seek_frame(self, frame: int) -> None:
        Gst = self._gst
        frame = max(0, frame)
        ns = int((frame / self.fps) * Gst.SECOND)
        with self._lock:
            self._parked = False
            self._last_frame_num = frame
        self._ld_pipeline.set_state(Gst.State.PAUSED)
        self._ld_pipeline.seek_simple(
            Gst.Format.TIME,
            Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
            ns,
        )
        self._current_rate = 1.0
        if self._osd_enabled and self._osd is not None:
            self._osd.set_property("text", f"{frame:05d}")

    def step_frame(self, delta: int) -> None:
        Gst = self._gst
        with self._lock:
            self._parked = False
        self._ld_pipeline.set_state(Gst.State.PAUSED)
        if delta > 0:
            self._ld_pipeline.send_event(
                Gst.Event.new_step(Gst.Format.BUFFERS, abs(delta), 1.0, True, False)
            )
            with self._lock:
                self._last_frame_num += delta
        else:
            self.seek_frame(max(0, self.get_current_frame() + delta))

    def set_audio_mode(self, mode: int) -> None:
        if self._vol is None or self._pan is None:
            return
        if mode == 0:
            self._vol.set_property("mute", True)
        elif mode == 1:
            self._vol.set_property("mute", False)
            self._pan.set_property("panorama", -1.0)
        elif mode == 2:
            self._vol.set_property("mute", False)
            self._pan.set_property("panorama", 1.0)
        else:
            self._vol.set_property("mute", False)
            self._pan.set_property("panorama", 0.0)

    def set_video_mode(self, mode: int) -> None:
        mode = max(0, min(2, mode))
        self._video_mode = mode
        if self._ld_pad is None:
            return

        if mode == 0:  # MSX capture only
            self._ld_pad.set_property("alpha", 0.0)
            if self._msx_pad is not None:
                self._msx_pad.set_property("alpha", 1.0)
            self._set_key_enabled(False)
        elif mode == 1:  # Superimpose (MSX black-keyed over LD)
            self._ld_pad.set_property("alpha", 1.0)
            if self._msx_pad is not None:
                self._msx_pad.set_property("alpha", 1.0)
            self._set_key_enabled(True)
        else:  # LD only
            self._ld_pad.set_property("alpha", 1.0)
            if self._msx_pad is not None:
                self._msx_pad.set_property("alpha", 0.0)
            self._set_key_enabled(False)

    def _set_key_enabled(self, enabled: bool) -> None:
        if self._msx_key is None:
            return
        if self.use_gl:
            Gst = self._gst
            key_val = 1.0 if enabled else 0.0
            uniforms = Gst.Structure.new_from_string(
                f"uniforms,u_key_enable=(float){key_val},u_threshold=(float){self.key_threshold}"
            )
            self._msx_key.set_property("uniforms", uniforms)
        else:
            self._msx_key.set_property("method", "custom" if enabled else "set")
            if not enabled:
                self._msx_key.set_property("alpha", 1.0)

    def set_osd(self, enabled: bool, text: str = "") -> None:
        self._osd_enabled = enabled
        if self._osd is None:
            return
        self._osd.set_property("silent", not enabled)
        if enabled:
            self._osd.set_property("text", text or f"{self._last_frame_num:05d}")

    def get_current_frame(self) -> int:
        if self._ld_pipeline is not None and self._gst is not None:
            ok, pos_ns = self._ld_pipeline.query_position(self._gst.Format.TIME)
            if ok and pos_ns >= 0:
                frame = int((pos_ns / self._gst.SECOND) * self.fps)
                with self._lock:
                    self._last_frame_num = frame
                return frame
        with self._lock:
            return self._last_frame_num
