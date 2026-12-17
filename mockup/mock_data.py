"""Fake flights and weather that evolve over time, for the display mockup.

Each call to Simulation.step() stands in for one 30-second data grab:
altitudes and distances drift, some flights leave, others arrive.
"""

import random

POOL = [
    # callsign, number, airline ICAO, airline name, origin, destination,
    # origin city, destination city, aircraft, registration[, aircraft type code]
    ("ASA1074", "AS1074", "ASA", "Alaska Airlines", "SEA", "SFO", "Seattle", "San Francisco", "Boeing 737 MAX 9", "N926AK"),
    ("SKW132K", "DL3682", "DAL", "Delta Connection", "SEA", "YVR", "Seattle", "Vancouver", "Embraer E175", "N274SY"),
    ("JZA806", "AC8806", "ACA", "Air Canada Express", "YVR", "SEA", "Vancouver", "Seattle", "Bombardier CRJ900", "C-GJAZ"),
    ("QXE2401", "AS2401", "QXE", "Horizon Air", "PDX", "SEA", "Portland", "Seattle", "Embraer E175", "N623QX"),
    ("UAL1520", "UA1520", "UAL", "United Airlines", "DEN", "SEA", "Denver", "Seattle", "Boeing 737-900", "N37422"),
    ("SWA2113", "WN2113", "SWA", "Southwest Airlines", "SEA", "OAK", "Seattle", "Oakland", "Boeing 737-8 MAX", "N8806Q"),
    ("BAW49", "BA49", "BAW", "British Airways", "LHR", "SEA", "London", "Seattle", "Boeing 787-10", "G-ZBLA"),
    ("JBU263", "B6263", "JBU", "JetBlue", "JFK", "SEA", "New York", "Seattle", "Airbus A321neo", "N2043J"),
    ("KEN2", "M52", "KEN", "Kenmore Air", "LKE", "FRD", "Seattle", "Friday Harbor", "DHC-3T Otter", "N50KA"),
    ("RFS717", "RFS717", "RFS", "Rainier Flight Service", "PAE", "PWT", "Everett", "Bremerton", "Cessna 172S Skyhawk SP", "N46FF"),
    ("N8440X", "", "", "", "ESD", "", "Eastsound", "", "Cessna 172C Skyhawk", "N8440X"),
    ("N1976B", "", "", "", "BFI", "", "Seattle", "", "Robinson R44 Raven II", "N1976B", "R44"),
    ("N135XM", "", "", "", "BFI", "", "Seattle", "", "Airbus Helicopters H135", "N135XM", "EC35"),  # medevac
    ("", "", "", "", "", "", "", "", "Gulfstream G500", ""),  # privacy-blocked
]

CONDITIONS = [
    ("rain", "Light rain"),
    ("cloudy", "Overcast"),
    ("partly", "Sunny intervals"),
    ("sun", "Sunny"),
    ("fog", "Mist"),
    ("snow", "Light snow"),
    ("thunder", "Thunderstorms"),
]


def _new_flight(rng, entry):
    (callsign, number, icao, airline, origin, dest,
     origin_name, dest_name, plane, registration, *code) = entry
    departing = origin == "SEA"
    return {
        "callsign": callsign,
        "number": number,
        "registration": registration,
        "airline_icao": icao,
        "airline_name": airline,
        "private": not icao,
        "blocked": not callsign,
        "origin": origin,
        "destination": dest,
        "origin_name": origin_name,
        "destination_name": dest_name,
        "plane": plane,
        "aircraft_code": code[0] if code else "",
        "altitude": rng.randrange(1500, 9500, 25),
        "vertical_speed": rng.randrange(800, 2600, 64)
        if departing
        else rng.choice([1, -1, -1, 0]) * rng.randrange(0, 2400, 64),
        "distance_km": rng.uniform(0.5, 14),
        "bearing": rng.uniform(0, 360),
        "heading": rng.uniform(0, 360),
    }


class Simulation:
    def __init__(self, seed=1):
        self.rng = random.Random(seed)
        self.flights = []
        self.target_count = None  # None = let traffic vary naturally
        self.weather_index = 0
        self.step()

    def step(self):
        rng = self.rng

        # Existing flights move on
        for f in self.flights:
            f["altitude"] = max(300, min(9975, f["altitude"] + f["vertical_speed"] * 0.5))
            f["distance_km"] = max(0.2, f["distance_km"] + rng.uniform(-3, 4))
            f["bearing"] = (f["bearing"] + rng.uniform(-20, 20)) % 360
        self.flights = [f for f in self.flights if f["distance_km"] < 16]

        want = self.target_count
        if want is None:
            want = rng.choice([0, 1, 2, 2, 3, 3, 4, 5, 5])

        active = {(f["callsign"], f["plane"]) for f in self.flights}
        available = [e for e in POOL if (e[0], e[8]) not in active]
        rng.shuffle(available)
        while len(self.flights) < want and available:
            self.flights.append(_new_flight(rng, available.pop()))
        while len(self.flights) > want:
            self.flights.pop(rng.randrange(len(self.flights)))

        self.flights.sort(key=lambda f: f["distance_km"])

        if rng.random() < 0.15:
            self.weather_index = (self.weather_index + 1) % len(CONDITIONS)

    def weather(self, now, units="metric", location="Seattle"):
        condition, label = CONDITIONS[self.weather_index]
        base = 7 + (self.weather_index % 3)
        if units == "imperial":
            return _to_fahrenheit(self._weather(now, condition, label, base, location))
        return self._weather(now, condition, label, base, location)

    def _weather(self, now, condition, label, base, location):
        return {
            "temp": base,
            "condition": condition,
            "label": label,
            "high": base + 3,
            "low": base - 4,
            "location": location,
            "hourly": [
                {
                    "hour": (now.hour + i) % 24,
                    "temp": base + (1 if i in (2, 3) else 0) - (i // 4),
                    "condition": CONDITIONS[(self.weather_index + i // 2) % len(CONDITIONS)][0],
                }
                for i in range(1, 7)
            ],
        }


def _to_fahrenheit(weather):
    f = lambda c: c * 9 / 5 + 32
    return {
        **weather,
        "temp": f(weather["temp"]),
        "high": f(weather["high"]),
        "low": f(weather["low"]),
        "hourly": [{**h, "temp": f(h["temp"])} for h in weather["hourly"]],
    }
