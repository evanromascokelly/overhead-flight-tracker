"""Airline lookup from ATC callsigns.

Airline callsigns start with the airline's three-letter ICAO code followed by
a digit (e.g. BAW1475, RYR4LT). Anything else (e.g. GBXYZ, N123AB) is treated
as a private / general-aviation flight.

FlightRadar24 can supply the airline ICAO directly; these tables are a
fallback, and the whole lookup for a tar1090 receiver (which only knows the
callsign). IATA codes are used to fetch airline icons. Extend as needed.
"""

import re

AIRLINES = {
    "AAL": "American Airlines",
    "ACA": "Air Canada",
    "AFR": "Air France",
    "ANA": "ANA",
    "ASA": "Alaska Airlines",
    "AUA": "Austrian",
    "AUR": "Aurigny",
    "BAW": "British Airways",
    "CAL": "China Airlines",
    "DAL": "Delta",
    "DLH": "Lufthansa",
    "EFW": "BA Euroflyer",
    "EIN": "Aer Lingus",
    "EXS": "Jet2",
    "EZY": "easyJet",
    "FDX": "FedEx",
    "FFT": "Frontier",
    "FIN": "Finnair",
    "HAL": "Hawaiian Airlines",
    "IBE": "Iberia",
    "ICE": "Icelandair",
    "JAL": "Japan Airlines",
    "JBU": "JetBlue",
    "KAL": "Korean Air",
    "KEN": "Kenmore Air",
    "KLM": "KLM",
    "LOG": "Loganair",
    "NKS": "Spirit",
    "QTR": "Qatar Airways",
    "QXE": "Horizon Air",
    "RYR": "Ryanair",
    "SAS": "SAS",
    "SHT": "British Airways",
    "SKW": "SkyWest",
    "SWA": "Southwest",
    "SWR": "Swiss",
    "TAP": "TAP Air Portugal",
    "TOM": "TUI Airways",
    "UAE": "Emirates",
    "UAL": "United",
    "UPS": "UPS",
    "VIR": "Virgin Atlantic",
    "WJA": "WestJet",
    "WZZ": "Wizz Air",
}

# ICAO -> IATA airline codes, for the icon lookup. Covers every airline above.
IATA = {
    "AAL": "AA",
    "ACA": "AC",
    "AFR": "AF",
    "ANA": "NH",
    "ASA": "AS",
    "AUA": "OS",
    "AUR": "GR",
    "BAW": "BA",
    "CAL": "CI",
    "DAL": "DL",
    "DLH": "LH",
    "EFW": "BA",
    "EIN": "EI",
    "EXS": "LS",
    "EZY": "U2",
    "FDX": "FX",
    "FFT": "F9",
    "FIN": "AY",
    "HAL": "HA",
    "IBE": "IB",
    "ICE": "FI",
    "JAL": "JL",
    "JBU": "B6",
    "KAL": "KE",
    "KEN": "M5",
    "KLM": "KL",
    "LOG": "LM",
    "NKS": "NK",
    "QTR": "QR",
    "QXE": "QX",
    "RYR": "FR",
    "SAS": "SK",
    "SHT": "BA",
    "SKW": "OO",
    "SWA": "WN",
    "SWR": "LX",
    "TAP": "TP",
    "TOM": "BY",
    "UAE": "EK",
    "UAL": "UA",
    "UPS": "5X",
    "VIR": "VS",
    "WJA": "WS",
    "WZZ": "W6",
}

_AIRLINE_CALLSIGN = re.compile(r"^([A-Z]{3})\d")


def airline_icao(callsign):
    """Return the ICAO airline code for a callsign, or None for private flights."""
    match = _AIRLINE_CALLSIGN.match((callsign or "").upper())
    return match.group(1) if match else None


def airline_name(icao):
    return AIRLINES.get(icao or "", "")


def airline_iata(icao):
    return IATA.get(icao or "", "")
