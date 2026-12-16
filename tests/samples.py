"""Made-up flights and weather for render tests (Seattle area)."""

from datetime import datetime

NOW = datetime(2026, 12, 16, 12, 58)


def flight(**overrides):
    base = {
        "callsign": "ASA1074",
        "number": "AS1074",
        "registration": "N500XA",
        "airline_icao": "ASA",
        "airline_iata": "AS",
        "airline_name": "Alaska Airlines",
        "private": False,
        "blocked": False,
        "origin": "SFO",
        "destination": "SEA",
        "origin_name": "San Francisco",
        "destination_name": "Seattle",
        "plane": "Boeing 737-890",
        "altitude": 4200,
        "vertical_speed": -704,
        "distance_km": 2.4,
        "bearing": 200,
        "heading": 5,
    }
    return {**base, **overrides}


AIRLINE = flight()
CODESHARE = flight(
    callsign="SKW3682", number="DL3682", registration="N900XB", airline_icao="DAL",
    airline_iata="DL", airline_name="Delta", origin="SEA", destination="YVR",
    origin_name="Seattle", destination_name="Vancouver", plane="Embraer E175LR",
    altitude=7350, vertical_speed=1856, distance_km=12.7, bearing=135,
)
PRIVATE = flight(
    callsign="N4821Q", number="", registration="N4821Q", airline_icao="", airline_iata="",
    airline_name="", private=True, origin="BFI", destination="", origin_name="Seattle",
    destination_name="", plane="Cessna 150F", altitude=2200, vertical_speed=-256,
    distance_km=0.4, bearing=90,
)
BLOCKED = flight(
    callsign="", number="", registration="", airline_icao="", airline_iata="",
    airline_name="", private=True, blocked=True, origin="", destination="",
    origin_name="", destination_name="", plane="Gulfstream G550", altitude=8900,
    vertical_speed=0, distance_km=6.1, bearing=270,
)
UNKNOWN_ROUTE = flight(
    callsign="UAL1520", number="UA1520", airline_icao="UAL", airline_iata="UA",
    airline_name="United Airlines", origin="", destination="", origin_name="",
    destination_name="", vertical_speed=None, distance_km=None, bearing=None,
)
LONG_NAMES = flight(
    callsign="XYZ717", number="XYZ717", airline_icao="XYZ", airline_iata="",
    airline_name="Northwest Regional Seaplane & Charter Flight Service Company",
    origin="LKE", destination="ZZZ",
    origin_name="Seattle Downtown Seaplane Base Passenger Terminal Building",
    destination_name="Example Municipal Airport (Example County)",
    plane="de Havilland Canada DHC-3T Vazar Turbine Otter Floatplane",
    altitude=9990, vertical_speed=2600, distance_km=15.95, bearing=315,
)
NO_DETAILS = {"callsign": "BAW49", "altitude": 3000}  # only the basic keys, no details



def weather(temp=9, units="metric", hourly=True, label="Light rain"):
    return {
        "temp": temp,
        "condition": "rain",
        "label": label,
        "high": temp + 3,
        "low": temp - 4,
        "location": "Seattle",
        "hourly": [
            {"hour": (13 + i) % 24, "temp": temp + i, "condition": "cloudy"} for i in range(6)
        ] if hourly else [],
    }
