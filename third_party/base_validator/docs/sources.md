# Sources, conflicts and limits

The **2026-11-17** snapshot covers the Clash of Titans update, including TH19 and changes to TH8–18. The [rules JSON](../rulesets/home-2026-11-17.json) records exact URLs, SHA-256 values and verification dates. The selector at `rulesets/current.json` points to maintained local data.

The October 4 and October 30 snapshots preserve their reviewed facts. The October 30 snapshot added earlier merger minimums and corrected banner thresholds, Firespitter directions and Multi-Gear Tower modes. See the [dated game-fact reviews](rules-verification.md).

## Permanent game data

The November snapshot uses Supercell’s public **19.32.5** game assets. The fingerprint identifies the exact asset set. Live phase timing comes from the in-game timer. [Fingerprint](https://game-assets.clashofclans.com/0f8af5ebc59dc7b88f884643c1fb8b57928113d6/fingerprint.json) · [Buildings](https://game-assets.clashofclans.com/0f8af5ebc59dc7b88f884643c1fb8b57928113d6/logic/buildings.csv) · [Town Hall counts](https://game-assets.clashofclans.com/0f8af5ebc59dc7b88f884643c1fb8b57928113d6/logic/townhall_levels.csv) · [Traps](https://game-assets.clashofclans.com/0f8af5ebc59dc7b88f884643c1fb8b57928113d6/logic/traps.csv)

The files have a `Sig:` prefix with a 68-byte header, followed by LZMA with a four-byte size field. For decoding with Python’s standard library, expand that size field to the LZMA-alone eight-byte size field. CSV row 1 contains headers; row 2 contains type names. Blank continuation fields inherit the preceding value within an entity; Town Hall count blanks inherit the previous Town Hall. Global arrays retain every continuation row as a separate array element. Retired altars, Builder Base objects, NPC-only content and unused placeholders are excluded. `tools/inspect_assets.py` inspects these reviewed fields from locally downloaded files; it neither installs code nor imports new rules automatically.

Official articles corroborate interpretation:

- [TH17 update](https://supercell.com/en/games/clashofclans/blog/game-updates/the-town-hall-17-update-is-here-2/): Eagle merge, Hero Hall/banners, Helper Hut.
- [Hero support](https://support.supercell.com/clash-of-clans/en/articles/about-heroes-pets-9.html): current Hall/hero availability.
- [TH18 update](https://supercell.com/en/games/clashofclans/blog/release-notes/town-hall-18-crash-lands-update/): Super Wizard mergers, Revenge Tower, Guardians and seasonal replacement behavior.
- [April 2026 update](https://supercell.com/en/games/clashofclans/blog/release-notes/the-sound-of-clash-update/): new ordinary levels, additional Air Bomb, wall upgrades.
- [June 2026 update](https://supercell.com/en/games/clashofclans/blog/release-notes/the-anime-fury-update-is-here/): remaining wall upgrades and further building levels.
- [August 2026 update](https://supercell.com/en/games/clashofclans/blog/release-notes/august-update-3/): later supercharges and seasonal bug fixes.
- [Clash of Titans release notes](https://supercell.com/en/games/clashofclans/blog/release-notes/the-clash-of-titans-update-is-rolling-out/) cover the November 16 launch, TH19 inventory and the updates available at earlier Town Halls.

## Merger progression evidence

The pinned globals set `REQUIRE_ALL_BUILDINGS_PLACED_FOR_TOWN_HALL_UPGRADE` to `TRUE`, and Supercell describes merging as permanent. Together with the prior Town Hall count limits, these imply that TH17 requires two Ricochet Cannons and two Multi-Archer Towers. TH18 requires three of each and one Multi-Gear Tower. The TH19 model carries those minimums forward and adds the two Super Wizard Towers available at TH18. [19.32.5 globals](https://game-assets.clashofclans.com/0f8af5ebc59dc7b88f884643c1fb8b57928113d6/logic/globals.csv) · [Supercell’s merger announcement](https://supercell.com/en/games/clashofclans/blog/game-updates/building-merging-th16/)

The model derives these minimums from the pinned assets. Live upgrade acceptance remains unconfirmed. The TH17 building row requires a level 7 Eagle Artillery as an ingredient, removing the separate Eagle slot from TH17 onward. Record only surviving objects in current inventory.

## Resolved discrepancies

| Claim | Evidence and treatment |
| --- | --- |
| TH18 has 400 walls | A community data repository added 75 upgradeable pieces to inventory. Official count data records 325. Upgrade batches do not add wall pieces. |
| Army Camp is 5×5 | Current official `Width`/`Height` are 4×4. Clan Castle is 3×3. Use current logical footprints, not sprite bounds or older tables. |
| Hero Hall unlocks at TH7 | Current assets and support put its first level at TH4. Old altars are excluded. Hero Journey’s TH7 unlock is a different feature. |
| All Crafted Defenses require the highest TH | [August phase announcement](https://supercell.com/en/games/clashofclans/blog/news/the-awesome-quest-is-here/) makes Phase 4 available from TH11. Current module assets also begin at TH11. This phase-specific evidence overrides the generic highest-TH sentence in [Crafted support](https://ingame.support.supercell.com/clash-of-clans/en/articles/crafted-defenses-3.html). |
| Three seasonal choices add three buildings | Choices use one Crafting Station footprint. Phase variants and module levels come from official seasonal asset tables. |
| Firecracker Tower requires Archer Tower level 12 | The support summary gives level 12. The release notes and the pinned `Firecracker Tower` recipe agree on Archer Tower level 21 plus Scattershot level 7. [Support summary](https://sc-clashofclans.zendesk.com/hc/en-us/articles/58611139541915-What-s-New) · [Release notes](https://supercell.com/en/games/clashofclans/blog/release-notes/the-clash-of-titans-update-is-rolling-out/) |
| TH19 can upgrade every wall to level 20 | The count table grants 350 walls. The building table sets `AmountCanBeUpgraded=150` at level 20, matching the release notes. |

The 44×44 board is a **reviewed model convention**, corroborated by the [author’s grid implementation](https://github.com/laurentDellaNegra/coc-layout-ai). It was not extracted from the downloaded CSV globals; independent live-game bounds measurement is unconfirmed. This limits game-acceptance claims while making the model's checks explicit.

## Copy Base links

[Official sharing examples](https://supercell.com/en/games/clashofclans/blog/esports/queen-walkers-war-layouts-2/) use HTTPS `link.clashofclans.com/<language>?action=OpenLayout&id=...`, with decoded IDs such as `TH12:HV:<opaque>` and `TH12:WB:<opaque>`. The parser checks host, action, one ID, TH prefix, village type and URL-safe payload characters. It checks layout TH/village consistency when a link is attached.

The payload is treated as opaque. No supported coordinate-to-link API or codec was established. A published link's date does not prove it still imports successfully. Manual construction followed by the game's own Share Layout feature is the supported workflow. Keep genuine links in private layouts when they identify private designs.

## Consequential uncertainty

The CLI does not fetch live account inventory. The account owner must check the declared account facts and any explicit template assumptions. Obstacles and event objects need measured footprints. Phase timing, sprite occlusion and editor acceptance must be checked in Clash. Unknown footprints or counts that could affect validation block a pass through ruleset `uncertainties` or object review status. Source attribution does not grant a license to redistribute Supercell material; see the [Fan Content Policy](https://supercell.com/en/fan-content-policy/).
