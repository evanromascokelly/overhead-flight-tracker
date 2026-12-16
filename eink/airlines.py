"""Airline lookup from ATC callsigns.

Airline callsigns start with the airline's three-letter ICAO code followed by
a digit (e.g. BAW1475, RYR4LT). Anything else (e.g. GBXYZ, N123AB) is treated
as a private / general-aviation flight.

FlightRadar24 can supply the airline ICAO directly; this table is a fallback
and for the mockup. Extend as needed.
"""

import re

AIRLINES = {
    "AAL": "American Airlines",
    "ACA": "Air Canada",
    "AFR": "Air France",
    "AUA": "Austrian",
    "AUR": "Aurigny",
    "BAW": "British Airways",
    "DAL": "Delta",
    "DLH": "Lufthansa",
    "EFW": "BA Euroflyer",
    "EIN": "Aer Lingus",
    "EXS": "Jet2",
    "EZY": "easyJet",
    "FIN": "Finnair",
    "IBE": "Iberia",
    "ICE": "Icelandair",
    "KLM": "KLM",
    "LOG": "Loganair",
    "QTR": "Qatar Airways",
    "RYR": "Ryanair",
    "SAS": "SAS",
    "SHT": "British Airways",
    "SWR": "Swiss",
    "TAP": "TAP Air Portugal",
    "TOM": "TUI Airways",
    "UAE": "Emirates",
    "UAL": "United",
    "VIR": "Virgin Atlantic",
    "WZZ": "Wizz Air",
}

_AIRLINE_CALLSIGN = re.compile(r"^([A-Z]{3})\d")


def airline_icao(callsign):
    """Return the ICAO airline code for a callsign, or None for private flights."""
    match = _AIRLINE_CALLSIGN.match((callsign or "").upper())
    return match.group(1) if match else None


def airline_name(icao):
    return AIRLINES.get(icao or "", "")
