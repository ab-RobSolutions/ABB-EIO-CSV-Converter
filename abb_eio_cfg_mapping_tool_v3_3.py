#!/usr/bin/env python3
# ABB EIO.cfg -> Siemens Mapping Tool
# Version 3.3
# - liest EIO.cfg direkt
# - erkennt RW-Version aus Header z.B. EIO:CFG_1.0:6:1::
# - RW5: Unit / UnitMap
# - RW6: Device / DeviceMap
# - DI/DO/GI/GO/AI/AO
# - Einzelbits und Bereiche, z.B. 30 oder 30-34
# - Systemsignale aus SYSSIG_IN / SYSSIG_OUT
# - Rechtsklick/Drag&Drop per sys.argv
# - Config-Datei config.txt neben EXE/Skript nur für OUTPUT_PATH
# - nur Python-Standardbibliothek

import csv
import re
import sys
from pathlib import Path
from datetime import datetime

VERSION = "3.3"
SUPPORTED_TYPES = {"DI", "DO", "GI", "GO", "AI", "AO"}

# Aus Sicht Siemens/SPS:
# ABB-Eingang = Signal kommt von SPS => Siemens Q
# ABB-Ausgang = Signal geht zur SPS => Siemens I
ABB_TO_SIEMENS_AREA = {
    "DI": "Q",
    "GI": "Q",
    "AI": "Q",
    "DO": "I",
    "GO": "I",
    "AO": "I",
}


def pause_exit(code=0):
    try:
        input("\nENTER zum Beenden...")
    except EOFError:
        pass
    sys.exit(code)


def clean(value):
    if value is None:
        return ""
    return str(value).strip().strip('"').strip()




def get_app_dir():
    """Ordner der EXE bzw. des Skripts. Dort liegt config.txt."""
    print("get app dir")
    if getattr(sys, "frozen", False):
        # PyInstaller-EXE
        print(Path(__file__).resolve().parent)
        return Path(sys.executable).resolve().parent
    # normales Python-Skript
    print(Path(__file__).resolve().parent)
    return Path(__file__).resolve().parent


def read_config():
    """Liest simple config.txt neben EXE/Skript. Aktuell nur OUTPUT_PATH."""
    config_path = get_app_dir() / "config.txt"
    config = {
        "OUTPUT_PATH": "",
    }

    if not config_path.exists():
        return config, config_path, False

    try:
        for raw_line in config_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip().upper()
            value = value.strip().strip('"')
            if key == "OUTPUT_PATH":
                config["OUTPUT_PATH"] = value
        return config, config_path, True
    except Exception:
        return config, config_path, False


def cfg_bool(value, default=False):
    v = clean(value).lower()
    if v in {"1", "true", "yes", "ja", "j", "on"}:
        return True
    if v in {"0", "false", "no", "nein", "n", "off"}:
        return False
    return default


def ask_int_default(prompt, default_value=""):
    default_value = clean(default_value)
    while True:
        if default_value:
            value = input(f"{prompt} [{default_value}]: ").strip()
            if value == "":
                value = default_value
        else:
            value = input(f"{prompt}: ").strip()

        try:
            return int(value)
        except ValueError:
            print("Bitte eine ganze Zahl eingeben.")


def safe_filename(value):
    value = clean(value)
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", value)
    return value or "device"


def ask_int(prompt):
    while True:
        value = input(prompt).strip()
        try:
            return int(value)
        except ValueError:
            print("Bitte eine ganze Zahl eingeben.")


def get_cfg_path():
    if len(sys.argv) > 1:
        return Path(sys.argv[1].strip().strip('"'))
    return Path(input("Pfad zur ABB EIO.cfg: ").strip().strip('"'))


def read_text(path):
    # ABB cfgs sind meist problemlos mit latin-1 oder utf-8 lesbar.
    for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
        try:
            return path.read_text(encoding=enc, errors="strict")
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="latin-1", errors="ignore")


def parse_header(text):
    """Liest Header wie: EIO:CFG_1.0:6:1::"""
    first_non_empty = ""
    for line in text.splitlines():
        line = line.strip()
        if line:
            first_non_empty = line
            break

    result = {
        "raw_header": first_non_empty,
        "cfg_version": "UNKNOWN",
        "rw_version": "UNKNOWN",
        "cfg_revision": "UNKNOWN",
    }

    m = re.match(r"^EIO:CFG_([^:]+):(\d+):(\d+)::", first_non_empty)
    if m:
        result["cfg_version"] = m.group(1)
        result["rw_version"] = m.group(2)
        result["cfg_revision"] = m.group(3)

    return result


def split_sections(text):
    """Zerlegt EIO.cfg grob in Sections: EIO_SIGNAL, SYSSIG_IN, SYSSIG_OUT usw."""
    sections = {}
    current = None
    buffer = []

    section_re = re.compile(r"^\s*([A-Z0-9_]+)\s*:\s*$")

    for line in text.splitlines():
        m = section_re.match(line)
        if m:
            if current is not None:
                sections[current] = "\n".join(buffer)
            current = m.group(1)
            buffer = []
        else:
            if current is not None:
                buffer.append(line)

    if current is not None:
        sections[current] = "\n".join(buffer)

    return sections


def join_continuation_lines(section_text):
    """ABB cfg nutzt manchmal Backslash am Zeilenende. Für Parser zusammenziehen."""
    lines = section_text.splitlines()
    joined = []
    current = ""

    for line in lines:
        raw = line.rstrip()
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            if current:
                joined.append(current.strip())
                current = ""
            continue

        if stripped.endswith("\\"):
            current += stripped[:-1] + " "
        else:
            current += stripped
            joined.append(current.strip())
            current = ""

    if current:
        joined.append(current.strip())

    return joined


def parse_params(line):
    """Extrahiert ABB-Parameter im Format -Key "Value" oder -Key Value."""
    params = {}
    # quoted values oder unquoted non-space values
    pattern = re.compile(r"-(\w+)\s+(?:\"([^\"]*)\"|(\S+))")
    for key, quoted, unquoted in pattern.findall(line):
        params[key] = quoted if quoted != "" else unquoted
    return params


def parse_eio_signals(section_text):
    signals = []
    for line in join_continuation_lines(section_text):
        if not line.startswith("-Name"):
            continue
        p = parse_params(line)
        name = clean(p.get("Name"))
        sig_type = clean(p.get("SignalType")).upper()
        device = clean(p.get("Device") or p.get("Unit"))
        device_map = clean(p.get("DeviceMap") or p.get("UnitMap"))

        if not name:
            continue

        signals.append({
            "name": name,
            "signal_type": sig_type,
            "device": device,
            "device_map": device_map,
            "raw_line": line,
        })
    return signals


def parse_syssig(section_text, direction):
    """direction = IN oder OUT. Rückgabe: signalname -> Beschreibung"""
    result = {}
    for line in join_continuation_lines(section_text):
        if not line.startswith("-"):
            continue
        p = parse_params(line)
        sig = clean(p.get("Signal"))
        if not sig:
            continue

        if direction == "OUT":
            status = clean(p.get("Status"))
            desc = f"OUT: {status}" if status else "OUT"
        else:
            action = clean(p.get("Action"))
            arg1 = clean(p.get("Arg1"))
            desc = f"IN: {action}" if action else "IN"
            if arg1:
                desc += f" ({arg1})"

        result[sig] = desc
    return result


def parse_device_map(value):
    """Akzeptiert '30' oder '30-34'. Gibt start, end, length zurück."""
    s = clean(value).replace(" ", "")
    if not s:
        raise ValueError("DeviceMap/UnitMap leer")

    if "-" in s:
        start_s, end_s = s.split("-", 1)
        start = int(start_s)
        end = int(end_s)
        if end < start:
            raise ValueError(f"Ungültiger Bereich: {s}")
        return start, end, end - start + 1

    bit = int(s)
    return bit, bit, 1


def siemens_address_for_range(start_bit, end_bit, length, start_byte, area):
    start_abs_byte = start_byte + (start_bit // 8)
    start_bit_nr = start_bit % 8
    end_abs_byte = start_byte + (end_bit // 8)
    end_bit_nr = end_bit % 8

    # Einzelbit: I50.7 / Q50.7
    if length == 1:
        return f"{area}{start_abs_byte}.{start_bit_nr}"

    # Byte/Word/DWord nur bei Byte-Grenze sauber als IB/IW/ID bzw. QB/QW/QD ausgeben
    if start_bit_nr == 0:
        if length == 8:
            return f"{area}B{start_abs_byte}"
        if length == 16:
            return f"{area}W{start_abs_byte}"
        if length == 32:
            return f"{area}D{start_abs_byte}"

    return f"{area}{start_abs_byte}.{start_bit_nr} - {area}{end_abs_byte}.{end_bit_nr} ({length} Bit)"


def get_devices(signals):
    devices = sorted({s["device"] for s in signals if clean(s.get("device"))})
    return devices


def choose_device(devices, default_device=""):
    if not devices:
        print("Keine Devices/Units in EIO_SIGNAL gefunden.")
        pause_exit(1)

    default_device = clean(default_device)
    default_index = None
    for idx, dev in enumerate(devices, start=1):
        if dev.lower() == default_device.lower():
            default_index = idx
            break

    print("\nGefundene Devices/Units:")
    for i, dev in enumerate(devices, start=1):
        marker = "  < Standard" if i == default_index else ""
        print(f"{i}: {dev}{marker}")

    while True:
        if default_index:
            raw = input(f"\nDevice-Nummer auswählen [{default_index}]: ").strip()
            if raw == "":
                return devices[default_index - 1]
            try:
                choice = int(raw)
            except ValueError:
                print("Bitte eine ganze Zahl eingeben.")
                continue
        else:
            choice = ask_int("\nDevice-Nummer auswählen: ")

        if 1 <= choice <= len(devices):
            return devices[choice - 1]
        print("Ungültige Auswahl.")


def ask_output_path(selected_device, config):
    """
    Wenn OUTPUT_PATH in config.txt gesetzt ist:
      -> Benutzer gibt nur Dateinamen ein, Pfad kommt aus Config.
    Wenn keine Config oder kein OUTPUT_PATH gesetzt ist:
      -> Benutzer gibt kompletten Ausgabepfad inkl. Dateiname ein.
    """
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_device = safe_filename(selected_device)
    default_name = f"mapping_{safe_device}_{timestamp}.csv"

    configured_output = clean(config.get("OUTPUT_PATH"))

    if configured_output:
        output_dir = Path(configured_output)
        print(f"\nStandard-Ausgabeordner aus config.txt: {output_dir}")
        print(f"Standard-Dateiname: {default_name}")

        user_name = input("Dateiname ohne Pfad (ENTER = Standard-Dateiname): ").strip().strip('"')
        if not user_name:
            user_name = default_name

        # Falls trotzdem ein kompletter Pfad eingegeben wird, akzeptieren wir ihn.
        candidate = Path(user_name)
        if candidate.is_absolute() or str(candidate.parent) not in ("", "."):
            out_path = candidate
        else:
            out_path = output_dir / candidate

    else:
        print("\nKein OUTPUT_PATH in config.txt gefunden oder config.txt fehlt.")
        print("Bitte kompletten Ausgabepfad inklusive Dateiname eingeben.")
        print(f"Vorschlag Dateiname: {default_name}")

        while True:
            user_path = input("Ausgabepfad inkl. Dateiname: ").strip().strip('"')
            if user_path:
                out_path = Path(user_path)
                break
            print("Bitte einen kompletten Pfad inklusive Dateiname eingeben.")

    if out_path.suffix.lower() != ".csv":
        out_path = out_path.with_suffix(".csv")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    return out_path


def build_mapping(signals, sys_map, selected_device, start_i, start_q):
    rows = []
    warnings = []

    for s in signals:
        if clean(s["device"]) != selected_device:
            continue

        sig_type = clean(s["signal_type"]).upper()
        if sig_type not in SUPPORTED_TYPES:
            continue

        device_map = clean(s["device_map"])
        if not device_map:
            warnings.append(f"Übersprungen, keine DeviceMap/UnitMap: {s['name']} ({sig_type})")
            continue

        try:
            start_bit, end_bit, length = parse_device_map(device_map)
        except Exception as exc:
            warnings.append(f"Übersprungen, ungültiges Mapping bei {s['name']}: {device_map} ({exc})")
            continue

        area = ABB_TO_SIEMENS_AREA.get(sig_type)
        if area == "I":
            start_byte = start_i
            direction = "ABB -> SPS"
        else:
            start_byte = start_q
            direction = "SPS -> ABB"

        siemens_addr = siemens_address_for_range(start_bit, end_bit, length, start_byte, area)

        rows.append({
            "ABB_Name": s["name"],
            "ABB_SignalType": sig_type,
            "ABB_Device_Unit": selected_device,
            "ABB_DeviceMap_UnitMap": device_map,
            "ABB_StartBit": start_bit,
            "ABB_EndBit": end_bit,
            "BitLength": length,
            "Siemens_Address": siemens_addr,
            "Direction": direction,
            "SystemSignal": sys_map.get(s["name"], ""),
        })

    rows.sort(key=lambda r: (r["ABB_SignalType"], int(r["ABB_StartBit"]), r["ABB_Name"]))
    return rows, warnings


def write_csv(out_path, rows, header_info, selected_device, start_i, start_q, warnings):
    fieldnames = [
        "ABB_Name",
        "ABB_SignalType",
        "ABB_Device_Unit",
        "ABB_DeviceMap_UnitMap",
        "ABB_StartBit",
        "ABB_EndBit",
        "BitLength",
        "Siemens_Address",
        "Direction",
        "SystemSignal",
    ]

    with out_path.open("w", newline="", encoding="utf-8-sig") as f:
        # Metadaten als Kommentarzeilen, Excel zeigt sie oben an.
        f.write(f"# ABB EIO Mapping Tool v{VERSION}\n")
        f.write(f"# RobotWare: {header_info.get('rw_version', 'UNKNOWN')}\n")
        f.write(f"# CFG Version: {header_info.get('cfg_version', 'UNKNOWN')}\n")
        f.write(f"# CFG Revision: {header_info.get('cfg_revision', 'UNKNOWN')}\n")
        f.write(f"# Device/Unit: {selected_device}\n")
        f.write(f"# Siemens Startbyte Eingänge I: {start_i}\n")
        f.write(f"# Siemens Startbyte Ausgänge Q: {start_q}\n")
        f.write(f"# Erstellt: {datetime.now().isoformat(timespec='seconds')}\n")
        f.write("#\n")

        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)

        if warnings:
            f.write("\n# WARNUNGEN\n")
            for w in warnings:
                f.write(f"# {w}\n")


def print_summary(rows, warnings, header_info, selected_device, out_path):
    counts = {}
    for r in rows:
        counts[r["ABB_SignalType"]] = counts.get(r["ABB_SignalType"], 0) + 1

    print("\nABB EIO Mapping Tool")
    print("====================")
    print(f"RobotWare : {header_info.get('rw_version', 'UNKNOWN')}")
    print(f"CFG Version: {header_info.get('cfg_version', 'UNKNOWN')}")
    print(f"Device    : {selected_device}")
    print("\nGemappte Signale:")
    if counts:
        for typ in sorted(counts):
            print(f"  {typ}: {counts[typ]}")
    else:
        print("  keine")
    print(f"\nWarnungen: {len(warnings)}")
    print(f"\nDatei erstellt:\n{out_path}")


def main():
    print(f"ABB EIO.cfg -> Siemens Mapping Tool v{VERSION}")
    print("===========================================")

    config, config_path, config_found = read_config()
    print(f"Config: {config_path}" + (" (gefunden)" if config_found else " (nicht gefunden, Defaults aktiv)"))

    cfg_path = get_cfg_path()
    if not cfg_path.exists():
        print(f"Datei nicht gefunden: {cfg_path}")
        pause_exit(1)

    text = read_text(cfg_path)
    header_info = parse_header(text)
    sections = split_sections(text)

    eio_text = sections.get("EIO_SIGNAL", "")
    if not eio_text:
        print("Section EIO_SIGNAL nicht gefunden.")
        pause_exit(1)

    signals = parse_eio_signals(eio_text)
    if not signals:
        print("Keine Signale in EIO_SIGNAL gefunden.")
        pause_exit(1)

    sys_map = {}
    if "SYSSIG_OUT" in sections:
        sys_map.update(parse_syssig(sections["SYSSIG_OUT"], "OUT"))
    if "SYSSIG_IN" in sections:
        sys_map.update(parse_syssig(sections["SYSSIG_IN"], "IN"))

    print("\nErkannte Datei:")
    print(f"  Header     : {header_info.get('raw_header', '')}")
    print(f"  RobotWare  : {header_info.get('rw_version', 'UNKNOWN')}")
    print(f"  CFG-Version: {header_info.get('cfg_version', 'UNKNOWN')}")
    print(f"  Signale    : {len(signals)}")
    print(f"  Systemsignale: {len(sys_map)}")

    devices = get_devices(signals)
    selected_device = choose_device(devices, "")

    start_i = ask_int("Siemens Startbyte Eingänge I: ")
    start_q = ask_int("Siemens Startbyte Ausgänge Q: ")
    print("CONFIG DEBUG:", config)
    out_path = ask_output_path(selected_device, config)

    rows, warnings = build_mapping(signals, sys_map, selected_device, start_i, start_q)
    write_csv(out_path, rows, header_info, selected_device, start_i, start_q, warnings)
    print_summary(rows, warnings, header_info, selected_device, out_path)
    pause_exit(0)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nAbgebrochen.")
        pause_exit(1)
    except Exception as exc:
        print(f"\nFEHLER: {exc}")
        pause_exit(1)
