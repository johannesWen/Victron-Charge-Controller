# GX dependency compatibility

On 2026-12-25 all four environments passed `uv pip check`, `pip check` and
imports of the Core GX config flow and this integration at `4d5d456`.
Each passed **58 GX loopback tests and 13 HA tests** (11 trust tests and
the [stop and soak scenarios](rehearsal.md)). Times are pytest durations
on CPython 3.14.10 with HA Core 2026.12.0 and pytest 9.2.0.

| Resolver inputs beyond requirements-dev.txt | victron-mqtt | paho-mqtt | GX | HA |
| --- | --- | --- | ---: | ---: |
| Minimum versions | 2026.11.6 | 2.1.0 | 121.52 s | 32.01 s |
| HA package constraints | 2026.12.11 | 2.1.0 | 120.09 s | 31.80 s |
| Shared with Core GX (constraints and manifest) | 2026.11.6 | 2.1.0 | 121.31 s | 31.46 s |
| Latest standalone libraries | 2026.12.11 | 2.2.0 | 119.54 s | 31.34 s |

**Use the shared row for coexistence with Core GX.** Its
[manifest](https://github.com/home-assistant/core/blob/2026.12.0/homeassistant/components/victron_gx/manifest.json)
requires exactly 2026.11.6. HA's package constraints alone fix Paho at 2.1.0
and leave victron-mqtt open. The standalone row exercises forward compatibility
outside those constraints. The component uses minimum versions so it accepts
both Core pins under [hassfest's custom requirement checks](https://github.com/home-assistant/core/blob/2026.12.3/script/hassfest/requirements.py#L478-L569).

An earlier run stopped under memory pressure while several suites ran
concurrently and environments occupied a RAM-backed temporary directory.
Six GX session cases failed before interruption. The incomplete log
captured no traceback. All four runs above passed those cases unchanged
with the environments on disk.

## Reproduce from the repository root

Run as an unprivileged user on Linux with OpenSSL, Mosquitto 2.0,
`mosquitto_passwd`, jq, uv and Python 3 with pip supporting `--python`.
The two floating resolutions can change with new releases. To replay a result, add
the two version pins in that row. Keep the environments on disk and run
the rows in sequence to avoid contention during timed broker checks.

```bash
set -eu
base=$(mktemp -d "$HOME/gx-tests.XXXXXXXX")
for row in minimum constrained shared latest; do
    case "$row" in
        minimum) set -- victron-mqtt==2026.11.6 paho-mqtt==2.1.0 ;;
        constrained) set -- -c "$ha/package_constraints.txt" ;;
        shared) set -- -c "$ha/package_constraints.txt" \
            "$(jq -r '.requirements[0]' "$ha/components/victron_gx/manifest.json")" ;;
        latest) set -- ;;
    esac
    uv venv --python 3.14 "$base/$row"
    py="$base/$row/bin/python"
    uv pip install --python "$py" -r requirements-dev.txt "$@"
    uv pip check --python "$py"
    python3 -m pip --python "$py" check
    ha="$base/$row/lib/python3.14/site-packages/homeassistant"
    "$py" -c 'import homeassistant.components.victron_gx.config_flow
from custom_components.victron_charge_control.victron import trust'
    "$py" -m pytest -q dev/gx/tests
    "$py" -m pytest -q tests/test_gx_trust.py tests/test_gx_stop_rehearsal.py --durations=5
done
```

## Attribution and distribution

The two victron-mqtt wheels declare MIT in their package metadata while their
included LICENSE files contain Apache 2.0 and credit Tomer-W (2025). Both Paho
wheels declare EPL-2.0 OR BSD-3-Clause. These packages are installed separately.
The controller archive includes the [community integration's Apache 2.0 license](https://github.com/tomer-w/ha-victron-mqtt/blob/763a71b3e6260b3c0da63de2c004ea3f50402271/LICENSE)
and a NOTICE describing the adapted sources and changes.
