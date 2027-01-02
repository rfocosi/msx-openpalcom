#!/usr/bin/env python3
"""Headless openMSX end-to-end verification for openpalcom.rom and opalcom.bin."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "target"

# Expected Pioneer Level III RS-232C ASCII commands (CR-terminated)
BASIC_COMMANDS = [
    'CALL REMOTE(0,"P+")',
    'CALL REMOTE(0,"P/")',
    'CALL REMOTE(0,"P@")',
    'CALL REMOTE(0,"S+")',
    'CALL REMOTE(0,"S-")',
    'CALL REMOTE(0,"M+")',
    'CALL REMOTE(0,"M-")',
    'CALL REMOTE(0,"F+")',
    'CALL REMOTE(0,"F-")',
    'CALL SEARCH(0,F,1500)',
    'CALL SEARCH(0,C,3)',
    'CALL SEARCH(0,"F",54000)',
    '_SEARCH(12000)',
    'CALL FRAME OFF',
    'CALL CHAPTER(5, GOSUB 1000)',
    'CALL IMPOSE',
    'CALL IMPOSE OFF',
    'CALL IMPOSE(0)',
    'CALL IMPOSE(1)',
    'CALL IMPOSE(2)',
    'CALL MUTE',
    'CALL MUTE OFF',
    'CALL EXTV(A):IF A=1 THEN CALL REMOTE(0,"D+")',
    'CALL VIDEO(1)',
    'CALL VIDEO(2)',
    'CALL PAN(1,2)',
    'CALL REMOTE(0,"C+C-")',
    'CALL LDRAW("FR2500SM")',
    'CALL LDRAW("60SP"+CHR$(13))',
    'CALL LDLIST',
    'CALL LDLIST(2)',
    'CALL LDLIST(0)',
    'CALL LDLOAD(1)',
    'CALL DEF UNIV(3,0)',
    'CALL BLIND(0)',
    'CALL LCOPY',
    'CALL SCLOAD("A")',
    'CALL SCSAVE("A")',
    'CALL SYMBOL(0,0,"X")',
    'CALL LD(0)',
]

EXPECTED_WIRE = (
    b"PL\rST\rRJ\r"
    b"NF\rNR\r"
    b"MF\rMR\r"
    b"SF\rSR\r"
    b"FR1500SE\r"
    b"CH3SE\r"
    b"FR54000SE\r"
    b"FR12000SE\r"
    b"0DS\r"
    b"CH5SE\r"
    b"1VD\r"
    b"0VD\r"
    b"0VD\r1VD\r2VD\r"
    b"0AD\r"
    b"3AD\r"
    b"1DS\r"
    b"1VD\r"
    b"2VD\r"
    b"120SP\r30SP\r"
    b"FR2500SM\r"
    b"60SP\r"
    b"LDLIST\r"
    b"LDLIST 2\r"
    b"LDLIST 0\r"
    b"LDLOAD 1\r"
    b"PL\r"
)


def tcl_escape(s: str) -> str:
    """Escape a string for a TCL double-quoted literal."""
    return (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("$", "\\$")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def run_openmsx_case(
    name: str,
    machine: str,
    extra_args: list[str],
    setup_cmds: list[str],
    boot_wait_s: float = 8.0,
) -> tuple[bytes, str]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        log_path = tmp_path / "printer.log"
        scr_path = tmp_path / "screen.txt"

        all_cmds = (
            setup_cmds
            + BASIC_COMMANDS
            + [
                "CALL LDCFG(0)",
                "CALL LDCFG(2)",
                "CALL LDCFG(0)",
                "CALL LDCFG(1)",
                "CALL LDCFG(9)",
                "CALL UNKNOWN",
                'PRINT "DONE_OK"',
            ]
        )

        # Feed commands in chunks through MSX keyboard buffer (type_via_keybuf)
        tcl_cmd_list = " ".join(f'"{tcl_escape(c)}"' for c in all_cmds)
        tcl_prog = (
            "proc run_steps {steps} {"
            "  if {[llength $steps] == 0} {"
            f'    set f [open "{scr_path}" w];'
            "    puts $f [get_screen];"
            "    close $f;"
            "    unplug printerport;"
            "    exit 0;"
            "  };"
            "  set cmd [lindex $steps 0];"
            "  set rest [lrange $steps 1 end];"
            '  type_via_keybuf "${cmd}\\r";'
            "  after time 2.5 [list run_steps $rest];"
            "}"
        )

        control_cmds = [
            "set speed 9999",
            "set throttle off",
            f'set printerlogfilename "{log_path}"',
            "plug printerport logger",
            "set power on",
            tcl_prog,
            f"after time {boot_wait_s} [list run_steps [list {tcl_cmd_list}]]",
        ]
        stdin_payload = "".join(f"<command>{xml_escape(c)}</command>\n" for c in control_cmds)

        env = os.environ.copy()
        env["SDL_VIDEODRIVER"] = "dummy"
        env["SDL_AUDIODRIVER"] = "dummy"

        cmd = [
            "openmsx",
            "-machine",
            machine,
            *extra_args,
            "-control",
            "stdio",
        ]
        res = subprocess.run(
            cmd,
            input=stdin_payload,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if res.returncode != 0 and not scr_path.exists():
            raise RuntimeError(
                f"[{name}] openMSX exited {res.returncode}\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
            )
        if 'result="nok"' in res.stdout:
            raise RuntimeError(f"[{name}] openMSX command failed:\n{res.stdout}")

        wire = log_path.read_bytes() if log_path.exists() else b""
        screen = scr_path.read_text(encoding="utf-8", errors="replace") if scr_path.exists() else ""
        if not screen:
            print(f"  [WARN] Empty screen capture for {name}. STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        return wire, screen


def verify_result(name: str, wire: bytes, screen: str) -> bool:
    ok = True
    print(f"\n=== Verification: {name} ===")
    if wire == EXPECTED_WIRE:
        print(f"  [PASS] Wire log matches ({len(wire)} bytes): {wire!r}")
    else:
        print(f"  [FAIL] Wire log mismatch!")
        print(f"    Expected ({len(EXPECTED_WIRE)}): {EXPECTED_WIRE!r}")
        print(f"    Actual   ({len(wire)}): {wire!r}")
        ok = False

    lines = [ln.strip() for ln in screen.splitlines()]
    checks = [
        ("CALL LDCFG(0) printed '1 = Parallel printer port'", "1 = Parallel printer port" in lines),
        ("CALL LDCFG(0) printed '2 = RS-232C'", "2 = RS-232C" in lines),
        ("CALL LDCFG(9) printed 'Invalid mode (0-2)'", any("Invalid mode (0-2)" in ln for ln in lines)),
        ("CALL UNKNOWN reported 'Syntax error'", any("Syntax error" in ln for ln in lines)),
        ("No unexpected 'Syntax error' count (exactly 1)", sum("Syntax error" in ln for ln in lines) == 1),
        ("BASIC stayed responsive ('DONE_OK')", any("DONE_OK" in ln for ln in lines)),
    ]
    for label, passed in checks:
        print(f"  [{'PASS' if passed else 'FAIL'}] {label}")
        if not passed:
            ok = False

    if not ok:
        print("  --- Captured screen ---")
        print(screen)
    return ok


CAS_HEADER = bytes.fromhex("1FA6DEBACC137D74")


def build_ascii_cas(bas_source: str, name: str = "LDTEST") -> bytes:
    """Build a valid single-block MSX ASCII BASIC .cas tape image."""
    name_bytes = name.encode("ascii")[:6].ljust(6, b" ")
    payload = bas_source.replace("\n", "\r\n").encode("ascii") + b"\x1a"
    pad = (-len(payload)) % 256
    data_block = payload + (b"\x00" * pad)
    return CAS_HEADER + (b"\xEA" * 10) + name_bytes + CAS_HEADER + data_block


def run_cas_boot_case(
    name: str,
    machine: str,
    extra_args: list[str],
    setup_cmds: list[str],
    boot_wait_s: float = 8.0,
) -> tuple[bytes, str]:
    """End-to-end test: CALL LD emits LD\\r, queues RUN\"CAS:\", loads & runs .BAS from tape."""
    bas = '10 CALL REMOTE(0,"P+")\n20 CALL SEARCH(0,F,777)\n'
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        log_path = tmp_path / "printer.log"
        scr_path = tmp_path / "screen.txt"
        cas_path = tmp_path / "ldtest.cas"
        cas_path.write_bytes(build_ascii_cas(bas))

        all_cmds = setup_cmds + ["CALL LD"]
        tcl_cmd_list = " ".join(f'"{tcl_escape(c)}"' for c in all_cmds)
        tcl_prog = (
            "proc run_steps {steps} {"
            "  if {[llength $steps] == 0} {"
            f'    set f [open "{scr_path}" w];'
            "    puts $f [get_screen];"
            "    close $f;"
            "    unplug printerport;"
            "    exit 0;"
            "  };"
            "  set cmd [lindex $steps 0];"
            "  set rest [lrange $steps 1 end];"
            '  type_via_keybuf "${cmd}\\r";'
            "  set delay [expr {[llength $rest] == 0 ? 12.0 : 2.5}];"
            "  after time $delay [list run_steps $rest];"
            "}"
        )

        control_cmds = [
            "set speed 9999",
            "set throttle off",
            f'set printerlogfilename "{log_path}"',
            "plug printerport logger",
            f'cassetteplayer insert "{cas_path}"',
            "cassetteplayer rewind",
            "set power on",
            tcl_prog,
            f"after time {boot_wait_s} [list run_steps [list {tcl_cmd_list}]]",
        ]
        stdin_payload = "".join(f"<command>{xml_escape(c)}</command>\n" for c in control_cmds)

        env = os.environ.copy()
        env["SDL_VIDEODRIVER"] = "dummy"
        env["SDL_AUDIODRIVER"] = "dummy"

        cmd = [
            "openmsx",
            "-machine",
            machine,
            *extra_args,
            "-control",
            "stdio",
        ]
        res = subprocess.run(
            cmd,
            input=stdin_payload,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if res.returncode != 0 and not scr_path.exists():
            raise RuntimeError(
                f"[{name}] openMSX exited {res.returncode}\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
            )
        if 'result="nok"' in res.stdout:
            raise RuntimeError(f"[{name}] openMSX command failed:\n{res.stdout}")

        wire = log_path.read_bytes() if log_path.exists() else b""
        screen = scr_path.read_text(encoding="utf-8", errors="replace") if scr_path.exists() else ""
        return wire, screen


def main() -> int:
    rom_path = TARGET / "openpalcom.rom"
    bin_path = TARGET / "opalcom.bin"
    if not rom_path.exists() or not bin_path.exists():
        print("ERROR: Build target/openpalcom.rom and target/opalcom.bin first (`make all`).")
        return 1

    # 1. Verify binary headers & sizes
    rom_bytes = rom_path.read_bytes()
    bin_bytes = bin_path.read_bytes()
    assert len(rom_bytes) == 16384, f"openpalcom.rom size {len(rom_bytes)} != 16384"
    assert rom_bytes[:2] == b"AB", f"openpalcom.rom missing AB header: {rom_bytes[:2]!r}"
    assert bin_bytes[0] == 0xFE, f"opalcom.bin missing 0xFE header: {bin_bytes[0]:#x}"
    b_start = int.from_bytes(bin_bytes[1:3], "little")
    b_end = int.from_bytes(bin_bytes[3:5], "little")
    assert len(bin_bytes) == (b_end - b_start + 1) + 7, "opalcom.bin size mismatch vs header"
    print(f"[PASS] Header check: openpalcom.rom=16384B, opalcom.bin={len(bin_bytes)}B (0x{b_start:04X}-0x{b_end:04X})")

    # 2. Verify Cartridge ROM on MSX1
    rom_wire, rom_screen = run_openmsx_case(
        "openpalcom.rom (Toshiba HX-10)",
        "Toshiba_HX-10",
        ["-carta", str(rom_path)],
        [],
        boot_wait_s=8.0,
    )
    ok_rom = verify_result("openpalcom.rom", rom_wire, rom_screen)

    # 3. Verify RAM BIN on MSX2 Disk-BASIC (with double BLOAD for idempotency)
    bin_wire, bin_screen = run_openmsx_case(
        "opalcom.bin (Yamaha YIS-805-128R2)",
        "Yamaha_YIS-805-128R2",
        ["-diska", str(TARGET)],
        [
            "CLEAR 200,&HBFFF",
            'BLOAD"OPALCOM.BIN",R',
            'BLOAD"OPALCOM.BIN",R',
        ],
        boot_wait_s=12.0,
    )
    ok_bin = verify_result("opalcom.bin", bin_wire, bin_screen)

    # 4. Verify end-to-end CALL LD cassette boot on both ROM and BIN
    expected_cas_wire = b"LD\rPL\rFR777SE\r"
    rom_cas_wire, rom_cas_scr = run_cas_boot_case(
        "openpalcom.rom CALL LD cassette boot",
        "Toshiba_HX-10",
        ["-carta", str(rom_path)],
        [],
        boot_wait_s=8.0,
    )
    ok_rom_cas = rom_cas_wire == expected_cas_wire
    print(f"\n=== Cassette Boot: openpalcom.rom ===")
    print(f"  [{'PASS' if ok_rom_cas else 'FAIL'}] wire={rom_cas_wire!r} (expected {expected_cas_wire!r})")
    if not ok_rom_cas:
        print(rom_cas_scr)

    bin_cas_wire, bin_cas_scr = run_cas_boot_case(
        "opalcom.bin CALL LD cassette boot",
        "Yamaha_YIS-805-128R2",
        ["-diska", str(TARGET)],
        [
            "CLEAR 200,&HBFFF",
            'BLOAD"OPALCOM.BIN",R',
        ],
        boot_wait_s=12.0,
    )
    ok_bin_cas = bin_cas_wire == expected_cas_wire
    print(f"\n=== Cassette Boot: opalcom.bin ===")
    print(f"  [{'PASS' if ok_bin_cas else 'FAIL'}] wire={bin_cas_wire!r} (expected {expected_cas_wire!r})")
    if not ok_bin_cas:
        print(bin_cas_scr)

    if ok_rom and ok_bin and ok_rom_cas and ok_bin_cas and rom_wire == bin_wire:
        print("\n[PASS] Byte-for-byte identical wire output & CALL LD cassette boot on both targets!")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
