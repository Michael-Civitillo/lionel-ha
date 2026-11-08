# Compatibility

Locomotives are grouped by family; the integration picks a capability profile per family
(override it in the options). Please add your engine with a
[compatibility report](https://github.com/Michael-Civitillo/lionel-ha/issues/new?template=compatibility_report.yml).

Legend: ✅ works · ⚠️ partial / untested detail · ❌ does not work · ❔ not yet tested

| Locomotive | Item no. | Family | Firmware | Speed / direction | Horn / bell | Headlight | Announcements | Volumes | Pitch | Smoke | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Thomas & Friends LionChief set (2025) | — | LionChief / BT 5.0 era | ❔ | ❔ | ❔ | ❔ | ❔ | ❔ | ❔ | n/a | First test target of this project; results pending. |
| Pennsylvania Flyer LionChief | 6-83984 | LionChief | — | ✅ | ✅ | ✅ | ✅ 7 phrases (0–6) | ✅ | ⚠️ | n/a | Reported by third-party projects (jasper-186, iamjoshk). |
| The Polar Express LionChief (Berkshire 1225) | — | LionChief | — | ✅ | ✅ | ✅ | ✅ 6–8 phrases | ✅ | ⚠️ | n/a | Reported by third-party projects (idaband, pedasmith). |

## Families

| Family | Profile key | Default announcements | Smoke switch |
|---|---|---|---|
| LionChief (original Bluetooth, incl. 2023+ "Bluetooth 5.0" sets until proven different) | `lionchief` | 6 | no |
| LionChief Plus 2.0 | `lionchief_plus_2` | 6 | experimental, disabled by default |
| Legacy / Vision Line with Bluetooth | `legacy_bluetooth` | 6 | experimental, disabled by default |
