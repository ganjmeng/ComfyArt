# #1208 shared Blend edges locale gate

The two localized controls in Draft `f0c15fe8` were pinned by packaging. The existing #870 original-gate overlay also verifies normalized memory locales. Its normalizer encountered both new keys. In isolation, the unchanged overlay failed this guard with Chinese digest `450b9b882354031c409df9d0c2cc289f27c0984e4309735529e4bc7ea4e28029`. The direct follow-up verifies the two labels in each language before continuing the original normalized comparison.

| Local candidate | Source tree | Dist |
| --- | --- | --- |
| `e66dc498dc1a275dd960cfa4bc2993677a926889` on Draft `f0c15fe8` | `93015dfb6367e3d2fb1027efd7208b8b61026a19` | `947f5b3ea5e47e77514d41e021f3d5747d4454d4` |
| `33c61f3812cfd778cc076d4d140e951dcfb1bbc5` with the established 23-file #870 overlay | `6f507d40f3f11b45f4b4baadeb8593d706b27419` | `947f5b3ea5e47e77514d41e021f3d5747d4454d4` |

- [Before, with the established overlay](support-red.log.gz) shows the new locale guard failure.
- [After, with the established overlay](support-final.log.gz) passes all 85 targeted cases. Packaging covers 75, masked paste covers nine, and the memory localization guard passes.
- [Exact main](baseline-final.log.gz) and [the exact follow-up](exact-final.log.gz) reproduce the same historical memory locale guard mismatch with the same actual normalized SHA-256 `a88795b4e22deda6b89bc6b554bd1a94d93575e94dedbd20dfec613a67d6ea32`. The exact follow-up passes all 84 other targeted cases.

The [five-line patch](test-only.patch.gz) affects one test file. These were local targeted tests in an empty environment with the repository gate guard and the Python-only setting. The [hosted original gate](https://github.com/ganjmeng/ComfyArt/actions/runs/47945629665) was started for both pinned sources. Formal review remains pending.
