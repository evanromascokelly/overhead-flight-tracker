# Weather fixtures

**Hand-built from the providers' documentation, not recorded.** The provider
APIs weren't reachable when these were made. Replace them with recorded
responses (for Seattle, 47.61,-122.33) once they are.

All three describe the same made-up forecast for Seattle on 16-17 December
2026 (local time, UTC-8), fetched at 13:45 local: light rain now, clearing
through the evening. Sunrise is 07:52 and sunset 16:18.

- `open_meteo_seattle_f.json`, `open_meteo_seattle_c.json`: Open-Meteo
  `/v1/forecast` responses for the request `utilities.weather.open_meteo_url()`
  builds (`current` and `hourly` = `temperature_2m,weather_code,is_day`,
  `daily` = `temperature_2m_max,temperature_2m_min,sunrise,sunset`,
  `timezone=auto`, `forecast_days=2`), with `temperature_unit=fahrenheit` and
  `celsius`. Times are local ISO strings without an offset;
  `utc_offset_seconds` gives the offset. Format:
  https://open-meteo.com/en/docs
- `openweather_onecall_seattle.json`: an OpenWeather One Call API 3.0
  response with `units=imperial&exclude=minutely,alerts`. Times are Unix UTC;
  `timezone_offset` gives the offset; hourly starts at the current hour.
  Format: https://openweathermap.org/api/one-call-3
