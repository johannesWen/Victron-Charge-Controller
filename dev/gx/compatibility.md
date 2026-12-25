# GX dependency compatibility

Checked on 2026-12-25 with CPython 3.14.10 and Home Assistant 2026.12.0.
Each fresh environment passed the package consistency check, imported both
the Core GX config flow and this integration, and passed all nine loopback
TLS and pairing tests in `tests/test_gx_trust.py`.

| Resolver inputs in addition to requirements-dev.txt | victron-mqtt | paho-mqtt |
| --- | --- | --- |
| Minimum versions | 2026.11.6 | 2.1.0 |
| HA package constraints | 2026.12.11 | 2.1.0 |
| HA constraints and Core GX manifest together | 2026.11.6 | 2.1.0 |
| Latest standalone libraries | 2026.12.11 | 2.2.0 |

**Use the shared row for coexistence with Core GX.** Its
[manifest](https://github.com/home-assistant/core/blob/2026.12.0/homeassistant/components/victron_gx/manifest.json)
requires exactly 2026.11.6. HA's package constraints alone fix Paho at 2.1.0
and leave victron-mqtt open. The standalone row exercises forward compatibility
outside those constraints. The component uses minimum versions so it accepts
both Core pins under [hassfest's custom requirement checks](https://github.com/home-assistant/core/blob/2026.12.3/script/hassfest/requirements.py#L478-L569).

## Reproduce from the repository root

Use Linux with OpenSSL, jq and uv installed. The two floating resolutions
can change when new versions are published.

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
    ha="$base/$row/lib/python3.14/site-packages/homeassistant"
    "$py" -c 'import homeassistant.components.victron_gx.config_flow
from custom_components.victron_charge_control.victron import trust'
    "$py" -m pytest -q tests/test_gx_trust.py
done
```

## Attribution and distribution

The two victron-mqtt wheels declare MIT in their package metadata while their
included LICENSE files contain Apache 2.0 and credit Tomer-W (2025). Both Paho
wheels declare EPL-2.0 OR BSD-3-Clause. These packages are installed separately.
The controller archive includes the [community integration's Apache 2.0 license](https://github.com/tomer-w/ha-victron-mqtt/blob/763a71b3e6260b3c0da63de2c004ea3f50402271/LICENSE)
and a NOTICE describing the adapted sources and changes.
