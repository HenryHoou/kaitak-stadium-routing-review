# Kai Tak Stadium spectator circulation drawings

| Document | Where to look | Use in this model |
| --- | --- | --- |
| [2015 Harbourfront Commission concept presentation](https://www.hfc.org.hk/filemanager/files/TFKT-MPSC-2015_11_11_ppt.pdf#page=9) | PDF p. 9, slide numbered 8, Main Stadium. Two sections above two floor plans. | Identifies the relationship between the seating bowl and the lower concourse in the concept scheme. |
| [Town planning application A/K22/17](https://www.cstb.gov.hk/file_manager/en/documents/policies/s16_A_K22_17_0_gist.pdf#page=10) | PDF p. 8 site plan, p. 9 site sections, p. 10 Main Stadium Section A-A & B-B. Drawing MS000/GP303, reference design dated 18 October 2016, Work Stage 1. | Shows the east–west and north–south sections, the changes of level and accommodation behind the stands. The model uses its own elevation datum. |
| [Stadium row plan, 28 August 2024](https://github.com/andrewmmc/concert/blob/84e802c1ce6e480d72f7f419532b4532cc58c9c0/misc/kts/stadium_seating_plan.pdf) | Single sheet, first issue, NTS. Read coloured three-digit labels and gaps in the seat rows. Black digits within rows identify seats. Yellow L1/L2 labels identify blocks. | Source of the 42 green lower aisle marks and 40 upper marks. The four aligned north openings at 519–522 share a modelled split-flight detail. The geometry behind each marker, including the lower approach to the gallery, is interpreted. |
| [Main level directory](https://blog.hktvmall.com/wp-content/uploads/2025/10/WhatsApp-Image-2025-10-26-at-7.02.47-PM.jpeg) and [upper level directory](https://blog.hktvmall.com/wp-content/uploads/2025/10/WhatsApp-Image-2025-10-26-at-7.03.22-PM.jpeg) | Photographs of visitor signs. Read lower numbers, South Terrace arrows, gates, level labels and symbols. | Corroborates numbering and public connections. Lower 204–211 occur on the directory. Matching aisle geometry for these numbers is missing from the marked row-plan source. |
| [2025 Hong Kong Sevens wayfinding map](https://hksevens.com/assets/uploads/uploads/images/250325-HK7s-2025-Map-one-pager.pdf) and [venue seating map](https://www.kaitaksportspark.com.hk/venues-spaces/kai-tak-stadium) | Event circulation and spectator designation. | Supports the interpretation of public levels. Admissions, stage layout and gate availability are event-specific. |
| [Interior photograph](https://commons.wikimedia.org/wiki/File:Inside_the_Kai_Tak_stadium.jpg) and [contractor project photographs](https://www.hiphing.com.hk/en/projects/details.php?id=323) | Stand face, stair openings, frontage and seat rows. | Visual check on the recessed header and the open platform at the foot of the adjoining stairs. Photographs do not supply finished levels or clear widths. |

The 2021 landscape plan in the local drawing set shows the precinct, Southern Terrace and external levels on PDF p. 23. The harbour steps section on PDF p. 26 belongs to the waterfront. The model uses the spectator row plan and the stadium sections for the internal stairs. The public evidence used here ends short of an as-built aisle detail or a complete set of intermediate floor plans. The Buildings Department documents its registered, paid record inspection service. Availability of a full stadium set through that service has not been established. [Building Information Centre](https://www.bd.gov.hk/en/about-us/building-information-centre/index.html)

## Coverage in both stage layouts

The lower tier contains 101–110 and 201–240. The photographed L2 directory locates 204–211 along the rear of the west bank. Their placement uses the eight printed label positions registered between 203 and 212, with local clearance beside the 100 aisles. The eight rear entrances each have a distinct modelled stair, landing and gallery approach. The 2025 Sevens event map identifies the western hospitality area. The public material does not provide the finished thresholds or survey coordinates for these doors. Actual turn depths, event access and corridor alignments remain unmeasured.

The upper tier contains 501–540. Front flights at the two terrace ends (501 and 540) and the four west media bays (508–511) lack a confirmed detail. The building inspector identifies additional row-level gaps at the affected aisles. The study includes the South Terrace on L3. Public sources used here do not establish spectator routes through every suite and intermediate level.

The 90 visual aisles have a different granularity from the M1 simulation sectors. The 14 previously unresolved upper row approaches have modelled connections on both seat-facing sides. In split bays those sides belong to different stair flights. The floor inspector can play the same exported points used by the two-scene walk test. These display-only edits provide no new pedestrian capacities, approvals or changes to JuPedSim routing.

The west frontage registration, the list of upper study rows, and two short gallery approaches at 508 and 530 are recorded in `row_connections.json`. The nominal lateral offsets provide clearance in the source bowl. Site photography supports the interpretation of steps, recessed openings and landings. These sources do not establish the geometry of an individual row junction. [January 2025 on-site stadium photographs](https://www.dotdotnews.com/s/202501/03/AP67779576e4b079cd3fc25eb5.html) · [2025 spectator map](https://hksevens.com/assets/uploads/uploads/images/250325-HK7s-2025-Map-one-pager.pdf)

## Rebuild and check

Run from the repository root with the M1 display assets and both full-bowl presets available. Use a new destination for the editable Blender file.

~~~text
python m1_venue/build_upper_transfers.py
blender -b --python-exit-code 1 --python m1_venue/export_concourse.py -- --export-treads .venv/bowl-treads.npz
python m1_venue/build_row_access.py .venv/bowl-treads.npz ../zhuoshi-runs/full-bowl-presets
blender -b --python-exit-code 1 --python m1_venue/export_concourse.py
python m1_venue/build_public_floors.py ../zhuoshi-runs/full-bowl-presets
blender -b --python-exit-code 1 --python m1_venue/check_concourse.py -- ../zhuoshi-runs/row-upper-clearance.json
python m1_venue/check_public_floors.py --out ../zhuoshi-runs/row-floor-check.json
blender -b -Y ../Kai_Tak_Peak_Routes.blend --python-exit-code 1 --python m1_venue/build_north_hall.py
blender -b --python-exit-code 1 --python m1_venue/assemble_stage_study.py -- path/to/new-file.blend
blender -b path/to/new-file.blend --python-exit-code 1 --python m1_venue/check_stage_row_walks.py -- ../zhuoshi-runs/stage-row-walks.json
blender -b path/to/new-file.blend --python-exit-code 1 --python m1_venue/check_north_hall.py -- ../zhuoshi-runs/north-hall-check.json
~~~

The seam report lists direct contacts, contacts across a level landing and model row heights where a paired contact is still unconfirmed. These are mesh checks at sampled positions. They do not measure the built venue. The floor report separately checks reachability in each preset.

The North spectator concourse is the illustrative film collection in the original Blender west-station scene. Its first-row camera seat anchors a rigid fit to the registered bowl. A 40-degree turn relative to the local seat row provides clearance beneath Aisle 110. The threshold and stepped side returns join the two models. The public inspection uses the source camera walk through the first food and beverage hall. This placement and the display seat mask are specific to the architectural study.
