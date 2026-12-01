#!/usr/bin/env python3
# ABB EIO.cfg -> Siemens Mapping Tool
# Version 3.5
# - liest EIO.cfg direkt
# - erkennt RW-Version aus Header z.B. EIO:CFG_1.0:6:1::
# - RW5: Unit / UnitMap
# - RW6: Device / DeviceMap
# - DI/DO/GI/GO/AI/AO
# - Einzelbits und Bereiche, z.B. 30 oder 30-34
# - Systemsignale aus SYSSIG_IN / SYSSIG_OUT
# - Rechtsklick/Drag&Drop per sys.argv
# - Config-Datei config.txt neben EXE/Skript nur für OUTPUT_PATH
# - RW7/8: Device / DeviceMap, keine Systemsignalzuordnung
# - CSV und TIA-XLSX (openpyxl erforderlich fuer XLSX)

import csv
import ctypes
import locale
import os
import re
import sys
from pathlib import Path
from datetime import datetime
import openpyxl

VERSION = "4.1"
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


# Automatic UI language: German (Germany, Austria, Switzerland), English otherwise.
def language_from_locale(value):
    normalized = (value or "").split(".", 1)[0].split("@", 1)[0].replace("-", "_").lower()
    return "DE" if normalized in {"de_de", "de_at", "de_ch"} else "EN"


def get_system_language():
    if sys.platform == "win32":
        try:
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "DE" if lang_id in {0x0407, 0x0C07, 0x0807} else "EN"
        except (AttributeError, OSError):
            return "EN"
    try:
        value = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES")
                 or os.environ.get("LANG") or locale.getlocale()[0])
        return language_from_locale(value)
    except (ValueError, OSError):
        return "EN"


LANGUAGE = get_system_language()


def tr(de, en):
    return de if LANGUAGE == "DE" else en


def pause_exit(code=0):
    try:
        input(tr("\nENTER zum Beenden...", "\nPress ENTER to exit..."))
    except EOFError:
        pass
    sys.exit(code)


def clean(value):
    if value is None:
        return ""
    return str(value).strip().strip('"').strip()




def get_app_dir():
    """Ordner der EXE bzw. des Skripts. Dort liegt config.txt."""
    if getattr(sys, "frozen", False):
        # PyInstaller-EXE
        return Path(sys.executable).resolve().parent
    # normales Python-Skript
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
            print(tr("Bitte eine ganze Zahl eingeben.", "Please enter an integer."))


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
            print(tr("Bitte eine ganze Zahl eingeben.", "Please enter an integer."))


def get_cfg_path():
    if len(sys.argv) > 1:
        return Path(sys.argv[1].strip().strip('"'))
    return Path(input(tr("Pfad zur ABB EIO.cfg: ", "Path to ABB EIO.cfg: ")).strip().strip('"'))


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
        raise ValueError(tr("DeviceMap/UnitMap leer", "DeviceMap/UnitMap is empty"))

    if "-" in s:
        start_s, end_s = s.split("-", 1)
        start = int(start_s)
        end = int(end_s)
        if start < 0 or end < start:
            raise ValueError(tr(f"Ungültiger Bereich: {s}", f"Invalid range: {s}"))
        return start, end, end - start + 1

    bit = int(s)
    if bit < 0:
        raise ValueError(tr("Negative Bitadresse", "Negative bit address"))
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
        print(tr("Keine Devices/Units in EIO_SIGNAL gefunden.", "No devices/units found in EIO_SIGNAL."))
        pause_exit(1)

    default_device = clean(default_device)
    default_index = None
    for idx, dev in enumerate(devices, start=1):
        if dev.lower() == default_device.lower():
            default_index = idx
            break

    print(tr("\nGefundene Devices/Units:", "\nDetected devices/units:"))
    for i, dev in enumerate(devices, start=1):
        marker = tr("  < Standard", "  < Default") if i == default_index else ""
        print(f"{i}: {dev}{marker}")

    while True:
        if default_index:
            raw = input(tr(f"\nDevice-Nummer auswählen [{default_index}]: ", f"\nSelect device number [{default_index}]: ")).strip()
            if raw == "":
                return devices[default_index - 1]
            try:
                choice = int(raw)
            except ValueError:
                print(tr("Bitte eine ganze Zahl eingeben.", "Please enter an integer."))
                continue
        else:
            choice = ask_int(tr("\nDevice-Nummer auswählen: ", "\nSelect device number: "))

        if 1 <= choice <= len(devices):
            return devices[choice - 1]
        print(tr("Ungültige Auswahl.", "Invalid selection."))


def ask_output_path(selected_device, config, suffix=".csv"):
    """
    Wenn OUTPUT_PATH in config.txt gesetzt ist:
      -> Benutzer gibt nur Dateinamen ein, Pfad kommt aus Config.
    Wenn keine Config oder kein OUTPUT_PATH gesetzt ist:
      -> Benutzer gibt kompletten Ausgabepfad inkl. Dateiname ein.
    """
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_device = safe_filename(selected_device)
    default_name = f"mapping_{safe_device}_{timestamp}{suffix}"

    #configured_output = clean(config.get("OUTPUT_PATH"))
    configured_output = os.path.expandvars(config.get("OUTPUT_PATH"))

    if configured_output:
        output_dir = Path(configured_output)
        print(tr(f"\nStandard-Ausgabeordner aus config.txt: {output_dir}", f"\nDefault output directory from config.txt: {output_dir}"))
        print(tr(f"Standard-Dateiname: {default_name}", f"Default filename: {default_name}"))

        user_name = input(tr("Dateiname ohne Pfad (ENTER = Standard-Dateiname): ", "Filename without path (ENTER = default filename): ")).strip().strip('"')
        if not user_name:
            user_name = default_name

        # Falls trotzdem ein kompletter Pfad eingegeben wird, akzeptieren wir ihn.
        candidate = Path(user_name)
        if candidate.is_absolute() or str(candidate.parent) not in ("", "."):
            out_path = candidate
        else:
            out_path = output_dir / candidate

    else:
        print(tr("\nKein OUTPUT_PATH in config.txt gefunden oder config.txt fehlt.", "\nOUTPUT_PATH not set or config.txt missing."))
        print(tr("Bitte kompletten Ausgabepfad inklusive Dateiname eingeben.", "Please enter the full output path including filename."))
        print(tr(f"Vorschlag Dateiname: {default_name}", f"Suggested filename: {default_name}"))

        while True:
            user_path = input(tr("Ausgabepfad inkl. Dateiname: ", "Output path including filename: ")).strip().strip('"')
            if user_path:
                out_path = Path(user_path)
                break
            print(tr("Bitte einen kompletten Pfad inklusive Dateiname eingeben.", "Please enter a full path including filename."))

    if out_path.suffix.lower() != suffix:
        out_path = out_path.with_suffix(suffix)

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
            warnings.append(tr(f"Übersprungen, keine DeviceMap/UnitMap: {s['name']} ({sig_type})", f"Skipped, no DeviceMap/UnitMap: {s['name']} ({sig_type})"))
            continue

        try:
            start_bit, end_bit, length = parse_device_map(device_map)
        except Exception as exc:
            warnings.append(tr(f"Übersprungen, ungültiges Mapping bei {s['name']}: {device_map} ({exc})", f"Skipped, invalid mapping for {s['name']}: {device_map} ({exc})"))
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
        f.write(tr(f"# Siemens Startbyte Eingänge I: {start_i}\n", f"# Siemens input start byte I: {start_i}\n"))
        f.write(tr(f"# Siemens Startbyte Ausgänge Q: {start_q}\n", f"# Siemens output start byte Q: {start_q}\n"))
        f.write(tr(f"# Erstellt: {datetime.now().isoformat(timespec='seconds')}\n", f"# Created: {datetime.now().isoformat(timespec='seconds')}\n"))
        f.write("#\n")

        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)

        if warnings:
            f.write(tr("\n# WARNUNGEN\n", "\n# WARNINGS\n"))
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
    print(tr("\nGemappte Signale:", "\nMapped signals:"))
    if counts:
        for typ in sorted(counts):
            print(f"  {typ}: {counts[typ]}")
    else:
        print(tr("  keine", "  none"))
    print(tr(f"\nWarnungen: {len(warnings)}", f"\nWarnings: {len(warnings)}"))
    print(tr(f"\nDatei erstellt:\n{out_path}", f"\nFile(s) created:\n{out_path}"))


TIA_HEADERS = ["Name", "Path", "Data Type", "Logical Address", "Comment",
               "Hmi Visible", "Hmi Accessible", "Hmi Writeable",
               "Typeobject ID", "Version ID"]


def choose_export():
    print(tr("\nAusgabeformat:\n1: CSV\n2: XLSX (TIA Portal)\n3: CSV + XLSX", "\nOutput format:\n1: CSV\n2: XLSX (TIA Portal)\n3: CSV + XLSX"))
    while True:
        choice = input(tr("Auswahl [1]: ", "Selection [1]: ")).strip() or "1"
        if choice in {"1", "2", "3"}:
            return choice
        print(tr("Ungültige Auswahl.", "Invalid selection."))


def ask_start_byte(prompt):
    while True:
        value = ask_int(prompt)
        if value >= 0:
            return value
        print(tr("Startbyte darf nicht negativ sein.", "Start byte must not be negative."))


def build_tia_tags(rows, start_i, start_q, table_name, prefix=""):
    """Erzeugt TIA-Zeilen aus dem zentralen Mapping, ohne CSV zu verändern."""
    tags, warnings = [], []
    split_count = 0
    names = set()
    for row in rows:
        area = ABB_TO_SIEMENS_AREA[row["ABB_SignalType"]]
        base = start_i if area == "I" else start_q
        start = row["ABB_StartBit"]
        length = row["BitLength"]
        name = prefix + row["ABB_Name"]
        comment = f'{row["ABB_SignalType"]} | {row["ABB_Device_Unit"]} | Map {row["ABB_DeviceMap_UnitMap"]}'
        if row["SystemSignal"]:
            comment += " | " + row["SystemSignal"]
        if length == 1:
            parts = [(name, "Bool", f"%{area}{base + start // 8}.{start % 8}", comment)]
        elif start % 8 == 0 and length in (8, 16, 32):
            dtype, letter = {8: ("Byte", "B"), 16: ("Word", "W"), 32: ("DWord", "D")}[length]
            parts = [(name, dtype, f"%{area}{letter}{base + start // 8}", comment)]
        else:
            split_count += 1
            parts = [(f"{name}_Bit{i}", "Bool",
                      f"%{area}{base + (start+i)//8}.{(start+i)%8}",
                      f"{comment} | Bit {i}") for i in range(length)]
        for tag_name, dtype, address, desc in parts:
            if tag_name.casefold() in names:
                raise ValueError(tr(f"Doppelter TIA-Variablenname: {tag_name}", f"Duplicate TIA tag name: {tag_name}"))
            names.add(tag_name.casefold())
            tags.append([tag_name, table_name, dtype, address, desc,
                         "True", "True", "True", "", ""])
    return tags, split_count, warnings


def write_xlsx(out_path, tags):
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        raise RuntimeError(tr("XLSX benötigt openpyxl: python -m pip install openpyxl", "XLSX requires openpyxl: python -m pip install openpyxl")) from exc
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "PLC Tags"
    for values in [TIA_HEADERS, *tags]:
        sheet.append(values)
        # Alle Felder sind Text, auch die HMI-Flags. Keine Excel-Formeln.
        for cell in sheet[sheet.max_row]:
            cell.data_type = "s"
    workbook.save(out_path)


def main():
    print(f"ABB EIO.cfg -> Siemens Mapping Tool v{VERSION}")
    print("===========================================")

    config, config_path, config_found = read_config()
    print(f"Config: {config_path}" + (tr(" (gefunden)", " (found)") if config_found else tr(" (nicht gefunden, Defaults aktiv)", " (not found, defaults active)")))

    cfg_path = get_cfg_path()
    if not cfg_path.exists():
        print(tr(f"Datei nicht gefunden: {cfg_path}", f"File not found: {cfg_path}"))
        pause_exit(1)

    text = read_text(cfg_path)
    header_info = parse_header(text)
    sections = split_sections(text)

    eio_text = sections.get("EIO_SIGNAL", "")
    if not eio_text:
        print(tr("Section EIO_SIGNAL nicht gefunden.", "Section EIO_SIGNAL not found."))
        pause_exit(1)

    signals = parse_eio_signals(eio_text)
    if not signals:
        print(tr("Keine Signale in EIO_SIGNAL gefunden.", "No signals found in EIO_SIGNAL."))
        pause_exit(1)

    sys_map = {}
    if "SYSSIG_OUT" in sections:
        sys_map.update(parse_syssig(sections["SYSSIG_OUT"], "OUT"))
    if "SYSSIG_IN" in sections:
        sys_map.update(parse_syssig(sections["SYSSIG_IN"], "IN"))

    print(tr("\nErkannte Datei:", "\nDetected file:"))
    print(f"  Header     : {header_info.get('raw_header', '')}")
    print(f"  RobotWare  : {header_info.get('rw_version', 'UNKNOWN')}")
    print(f"  CFG-Version: {header_info.get('cfg_version', 'UNKNOWN')}")
    print(tr(f"  Signale    : {len(signals)}", f"  Signals    : {len(signals)}"))
    if header_info["rw_version"].isdigit() and int(header_info["rw_version"]) >= 7:
        print(tr("  Systemsignale: N/A (ab RW7 nicht in EIO.cfg)", "  System signals: N/A (not in EIO.cfg from RW7 onward)"))
    else:
        print(tr(f"  Systemsignale: {len(sys_map)}", f"  System signals: {len(sys_map)}"))

    devices = get_devices(signals)
    selected_device = choose_device(devices, "")

    start_i = ask_start_byte(tr("Siemens Startbyte Eingänge I: ", "Siemens input start byte I: "))
    start_q = ask_start_byte(tr("Siemens Startbyte Ausgänge Q: ", "Siemens output start byte Q: "))
    choice = choose_export()
    rows, warnings = build_mapping(signals, sys_map, selected_device, start_i, start_q)
    if choice in {"2", "3"}:
        table_name = input(tr(f"SPS-Variablentabelle [{selected_device}]: ", f"PLC tag table [{selected_device}]: ")).strip() or selected_device
        prefix = input(tr("Signalpräfix (ENTER = keines): ", "Signal prefix (ENTER = none): ")).strip()
        tags, split_count, tia_warnings = build_tia_tags(rows, start_i, start_q, table_name, prefix)
        warnings.extend(tia_warnings)
    out_path = ask_output_path(selected_device, config, ".xlsx" if choice == "2" else ".csv")
    paths = []
    if choice in {"2", "3"}:
        xlsx_path = out_path.with_suffix(".xlsx")
        write_xlsx(xlsx_path, tags)
        paths.append(xlsx_path)
    if choice in {"1", "3"}:
        csv_path = out_path.with_suffix(".csv")
        write_csv(csv_path, rows, header_info, selected_device, start_i, start_q, warnings)
        paths.append(csv_path)
    print_summary(rows, warnings, header_info, selected_device, "\n".join(map(str, paths)))
    if choice in {"2", "3"}:
        print(tr(f"Exportierte TIA-Variablen: {len(tags)}", f"Exported TIA tags: {len(tags)}"))
        print(tr(f"Aufgeteilte Signale: {split_count}", f"Split signals: {split_count}"))
    for warning in warnings:
        print(tr(f"WARNUNG: {warning}", f"WARNING: {warning}"))
    pause_exit(0)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(tr("\nAbgebrochen.", "\nCancelled."))
        pause_exit(1)
    except Exception as exc:
        print(tr(f"\nFEHLER: {exc}", f"\nERROR: {exc}"))
        pause_exit(1)
