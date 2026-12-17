"""Aircraft kind from what the flight sources report.

FlightRadar24 and tar1090 both give the ICAO type designator as
"aircraft_code" (e.g. "R44", "EC35") and a model text as "plane" (e.g.
"Robinson R44 Raven II"); tar1090 also gives the ADS-B emitter category,
where "A7" means rotorcraft.
"""

import re

# ICAO type designators of common helicopters.
ROTORCRAFT_CODES = {
    # Robinson
    "R22", "R44", "R66",
    # Airbus Helicopters / Eurocopter / Aerospatiale
    "EC20", "EC25", "EC30", "EC35", "EC45", "EC55", "EC75", "AS32", "AS3B", "AS50",
    "AS55", "AS65", "H125", "H130", "H135", "H145", "H155", "H160", "H175", "H215",
    "H225", "BK17", "B105", "GAZL", "ALO2", "ALO3", "PUMA", "SUPU", "NH90",
    # Bell
    "B06", "B06T", "B212", "B222", "B230", "B407", "B412", "B427", "B429", "B430",
    "B47G", "B505", "B525", "UH1", "UH1Y", "AH1",
    # Sikorsky
    "S61", "S64", "S70", "S76", "S92", "H60", "H53", "H53S",
    # Leonardo / AgustaWestland
    "A109", "A119", "A129", "A139", "A149", "A169", "A189", "AW09", "LYNX", "EH10",
    # MD Helicopters / Hughes
    "MD52", "MD60", "H500", "H520", "EXPL",
    # Others
    "H269", "S300", "S330", "EN28", "EN48", "CABR", "GUIM", "H47", "MI8", "MI17",
    "KA32", "KMAX",
}

_ROTORCRAFT_MODEL = re.compile(
    r"helicopter|robinson|eurocopter|sikorsky|agusta|"
    r"hughes 369|enstrom|schweizer (?:269|300|333)|guimbal|kaman|"
    r"\bbell\s?(?:2\d\d|4\d\d|47|505|525)(?!\d)|\bAW1\d\d(?!\d)|\bR-?(?:22|44|66)\b|"
    r"\b(?:EC|H)1[2-7]\d(?!\d)|\bBK ?117\b",
    re.IGNORECASE,
)


def is_rotorcraft(flight):
    """True if the flight's type code, ADS-B category or model is a helicopter."""
    code = (flight.get("aircraft_code") or "").strip().upper()
    if code in ROTORCRAFT_CODES:
        return True
    if (flight.get("category") or "").strip().upper() == "A7":
        return True
    return bool(_ROTORCRAFT_MODEL.search(flight.get("plane") or ""))
