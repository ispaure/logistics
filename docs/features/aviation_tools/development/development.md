# Aviation Tools

The desktop feature presents flight calculations and supplied reference data.
Its UI parses inputs and displays results; the calculation modules own the
numerical behavior and data limits.

Aviation Tools incorporates the former `ft` / Flight Tools project by Marc-André Voyer.

## Follow a distance calculation

Open **Aviation Tools → Distance** and enter origin `0, 0` and destination
`0, 1`. `Python/features/aviation_tools/desktop/page.py:distance` formats the result
from the navigation calculation. The focused fixtures check the numerical
reference (about 60.04046 NM), invalid input and retry without needing a service:

```sh
python3 dev.py test desktop --exact-file Python/features/aviation_tools/tests/desktop/test_aviation_tools.py
```

`navigation/flight.py` owns navigation and wind math (`navigation/vectors.py` and `navigation/weather.py` hold the vector and ISA temperature helpers). `airports/catalog.py` reads the airport list, and `aircraft/fleet.py` with `aircraft/cruise_performance.py` and `aircraft/airspeed_calibration.py` reads the aircraft charts. The KIAS chart interpolates flaps-up data and rejects out-of-chart speeds. KTAS → KIAS supports 2,000 ft. The cruise chart selects the closest altitude, adjusts temperature by 2 °C per 1,000 ft, then looks up the closest chart temperature and RPM. Missing combinations fail. These are historical data and approximations.

Import `DatasetBrowser` from `desktop.dataset_browser`. Its old `desktop.page` import warns and still resolves. The CSV datasets live in `datasets/`, located through `datasets.DATA_DIR`. See the [desktop controls](../user/user.md) and [mobile availability](../user_mobile/user_mobile.md).
