# Stadium to MTR station entrances

Open **Station walking routes** in the Stadium view. Choose a gate and either station's Exit D. The outdoor distance includes short links from the gate point to the mapped path and from the path to the station entrance. Indoor distances are excluded from that figure.

The outdoor graph uses the Hong Kong Lands Department 3D Pedestrian Network, layer 0 of `landsd_rcd_1637222018065_52265`. The source extract covers EPSG:2326 eastings 837500–838900 and northings 820050–821750. All 5,347 object IDs were reconciled with the paginated extract. Routing uses enabled outdoor segments, excludes service lanes and access-time-controlled segments, respects direction, and connects matching XYZ vertices to millimetre precision. It selects a shortest mapped walking path. Organisers may operate different routes on specific dates. [Lands Department dataset](https://portal.csdi.gov.hk/csdi-webpage/dataset/landsd_rcd_1637222018065_52265) · [MTR post-event guide, page 5](https://www.mtr.com.hk/archive/corporate/en/press_release/PR-25-010-E.pdf#page=5)

Ten main-level gate points use the project's OSM extract. B2, D1 and K1 are approximate positions interpolated between adjacent mapped gates using the organiser's map. The station D entrances use OpenStreetMap nodes 7208625807 and 8821676013, © OpenStreetMap contributors, ODbL. The gate and station connectors are estimates. X and Y appear in individual event guides as ground-level admission points and lack confirmed dispersal alignments in this model. [Organiser's map, page 7](https://tegsport.com.au/wp-content/uploads/2025/07/Hong-Kong-Football-Festival-2025-Event-Guide-Final.pdf#page=7)

The full-bowl experimental layout extends the existing M1 assumptions across L0 and L2. It contains 34 origin zones, 24 concourse cells, ten gates and four assumed pitch connections. Its seating gaps, venue shell, stage exclusion and population derive from the existing Blender export. Its gate paths follow model boundary crossings and JuPedSim walkable geometry. Public maps locate spectator areas around the bowl but do not provide five floors of surveyed indoor circulation. A separate Lands Department indoor-network query returned zero features for the stadium envelope. Fifteen middle/upper-tier aisle traces follow gaps between model seat rows. They stop at the last supported position. Their vertical connection to L2 remains unknown. No traffic from these partial paths is counted in the experiment. The upstream team's v0.2 acceptance scope remains the western layout. [Public seating and gate map](https://hksevens.com/assets/uploads/uploads/images/250312_KTS-Map-General-Ticket-app-v2.8.pdf) · [Lands Department indoor network](https://portal.csdi.gov.hk/csdi-webpage/dataset/landsd_rcd_1742809197336_78665)

Rebuild locally from the repository root with the project Python environment and the archived government extract. The two layout variants use different zone IDs. The dashboard route file is bound to the source Blender fingerprint.

```powershell
python m1_venue/build_layout.py --all-presets --full-bowl-out ../zhuoshi-runs/full-bowl-presets
python m1_venue/build_station_routes.py ../zhuoshi-runs ../zhuoshi-runs/full-bowl-presets m5_dashboard/public/station-routes.json
python m1_venue/build_station_routes.py ../zhuoshi-runs ../zhuoshi-runs/full-bowl-presets/presets/south_end m5_dashboard/public/station-routes-south.json
python -m testbed.station_arrivals ../zhuoshi-runs/full-lower-station-smoke --out ../zhuoshi-runs/full-lower-station-arrivals --speed 1.2 --kai-tak-share 0.5
```

The arrival calculation starts each person's outdoor leg at their recorded simulated gate-exit time. Walking speed and station share are scenario inputs. It ends at the street entrance and omits queues, indoor railway travel, train service and back-pressure into the stadium.

## Stage layouts and upper-tier aisles

Choose **Stage layout** in the scenario panel. North and south use Haoran's stage definitions. South is a hypothetical mirror of the north stage about the pitch centre. The stage, screens, floor seats, occupied zones, recommended gate closure, simulation and replay catalogue follow the selection. Fixed stands and street routes retain their orientation. The west live model has 9,899 people with the north stage and 9,974 with the south stage. The separate L0/L2 full-bowl builds have 19,556 and 19,535 modelled occupants respectively.

In **Station walking routes**, choose an occupied lower-tier or floor origin to see a modelled indoor approach and the outdoor walk to either station. Each layout has 26 occupied origins. Ten main gates connect to the indoor graph. Three auxiliary gates are outdoor starting points. For a numbered L5 aisle, select Gate F or H and a station. **Play walk** follows one example spectator from the upper rows along the L5 concourse, down to the L2 concourse and out to the station entrance. The slider covers the full journey. **Full route** pauses the walk and fits the itinerary on screen.

The seating drawing locates the aisle marks. The photographed visitor directories show an open-ended L5 concourse, two down-escalator symbols around aisles 515–516 and 525–526, and corresponding escalators near F and H on L2. The route follows adjacent aisle numbers and keeps the L3 south terrace separate. A local fit places the L5 corridor against the existing seat geometry. The lower registration uses the gate arrows and neighbouring gate locations. The model constrains the upper escalator points to the shell. The pink transfer uses two modelled flights and a level turn between the directory endpoints. Intermediate landings, flight dimensions and event-day operating direction require independent confirmation. Both gates are assumed open for the walkthrough. [Seating plan](https://github.com/andrewmmc/concert/blob/84e802c1ce6e480d72f7f419532b4532cc58c9c0/misc/kts/stadium_seating_plan.pdf) · [L5 visitor directory](https://blog.hktvmall.com/wp-content/uploads/2025/10/WhatsApp-Image-2025-10-26-at-7.03.22-PM.jpeg) · [L2 visitor directory](https://blog.hktvmall.com/wp-content/uploads/2025/10/WhatsApp-Image-2025-10-26-at-7.02.47-PM.jpeg)

The turquoise outdoor segment follows the existing pedestrian network. The ends link to the venue gate and the station entrance. The event guide places both stations' D entrances on the public walking network serving these gates. The marker advances at 25 model metres per playback second. Timing, escalator queues and upper-tier crowd interactions remain outside this illustrative route playback. The JuPedSim population, live guidance and acceptance metrics continue to use the selected run's own inputs. [Football Festival visitor guide, pp. 24–25](https://tegsport.com.au/wp-content/uploads/2025/07/Hong-Kong-Football-Festival-2025-Event-Guide-Final.pdf)


Rebuild the editable assets with the project Python and Blender. Use new destination filenames for the two Blender outputs. The assembly uses the same lightweight shell as the dashboard and contains scenes for both stage configurations.

```powershell
python m1_venue/build_upper_aisles.py
python m1_venue/build_upper_transfers.py
node m5_dashboard/tools/check-upper-walks.mjs
blender --background --factory-startup --python-exit-code 1 --python m1_venue/export_upper_aisles.py -- ../zhuoshi-runs/Kai_Tak_L5_Aisles.blend
blender --background --factory-startup --python-exit-code 1 --python m1_venue/assemble_stage_study.py -- ../zhuoshi-runs/Kai_Tak_Stage_Layouts.blend
```

## Inspecting the building

Choose **Building circulation** in the Stadium view, then choose a level or a facility. The floor surfaces have editable triangle geometry and a per-layout export in the Blender circulation scenes. L0 contains the pitch areas for the selected stage. L2 contains the main ring, portals and gate areas. L3 covers the South Terrace. L5 contains an open-ended upper gallery and the 40 numbered aisle approaches. The study includes four provisional pitch ramps, five modelled terrace stairs, two escalator locations and eight paired lift symbols with L2 and L5 lobbies. Lift dimensions, shaft registration, intermediate stops and operating capacity require venue confirmation. Other floors and suite interiors require further floor data.

The model provides lateral openings beside the L5 stairs, with gallery decks through the existing bowl. A modelled visitor can reach an aisle landing without retracing the stair. Exported floor triangles and facility endpoints can be read from `m1_venue/out/public_floors.json`. The full-bowl root below contains the L0/L2 M1 zones for both stage presets.

```powershell
python m1_venue/build_upper_transfers.py
python m1_venue/build_public_floors.py ../zhuoshi-runs/full-bowl-presets
python m1_venue/build_bowl_registration.py
blender --background --factory-startup --python-exit-code 1 --python m1_venue/export_concourse.py
blender --background --factory-startup --python-exit-code 1 --python m1_venue/check_concourse.py
python m1_venue/check_public_floors.py
blender --background --factory-startup --python-exit-code 1 --python m1_venue/assemble_stage_study.py -- ../zhuoshi-runs/Kai_Tak_Building_Circulation.blend
```

The floor check reconstructs each level from its exported triangles. It runs point-to-point routing on the surface inset by a 0.36 m model body radius, checks the landing positions, then tests the inter-floor graph. The clearance audit samples the modelled upper-row, gallery and escalator routes at up to 0.10 m intervals and checks the exported revised bowl, display seats and circulation geometry. The checks describe the study geometry and do not establish event-day accessibility or passenger throughput.

The building inspector opens on the seating bowl with the event stage in place. Choose **Top view · north up** to inspect the lower stand shape. Its front edge follows eight points on the [August 2024 seating plan](https://github.com/andrewmmc/concert/blob/84e802c1ce6e480d72f7f419532b4532cc58c9c0/misc/kts/stadium_seating_plan.pdf). The drawing is marked NTS. A uniform scale is fitted to the 40 registered upper aisle ends subject to enclosing the existing pitch deck. Intermediate row positions are interpolated. The display transform is shared by the 3D seats, lower bowl, circulation surfaces and spectator positions. Absolute dimensions, seat-row elevations and clear widths remain provisional. Solver geometry, reported areas and historical runs still use the original M1 frame.

### Seating portals and gate forecourts

The front elevation of the upper seating shows a recessed opening, a header above it and a stepped aisle leading up from the rows below. The side of the passage that connects behind the seating, its dimensions and its lining in this study are inferred. The January 2025 photograph shows this arrangement on the opposite stand, above the illuminated fascia. The contractor's seating-bowl photograph shows how row stairs divide the seating banks. [Interior photograph by 任晏延, 18 January 2025](https://commons.wikimedia.org/wiki/File:Inside_the_Kai_Tak_stadium.jpg) · [Hip Hing project gallery, Seating Bowl](https://www.hiphing.com.hk/en/projects/details.php?id=323)

The numbered openings are located on the public L5 directory and the row-by-row seating plan. The model represents 38 typical openings with a pair of sidewalls and an overhead slab. It includes a front stepped approach for 34 of these. Aisles 501 and 540 adjoin the South Terrace. The layouts below 508–511 differ around the media seating. These six front approaches need further evidence. All lengths, rises and passage turns in the display model remain provisional. [L5 visitor directory photograph](https://blog.hktvmall.com/wp-content/uploads/2025/10/WhatsApp-Image-2025-10-26-at-7.03.22-PM.jpeg) · [Seating plan, August 2024](https://github.com/andrewmmc/concert/blob/84e802c1ce6e480d72f7f419532b4532cc58c9c0/misc/kts/stadium_seating_plan.pdf)

Lettered stadium gates serve event-specific admission arrangements. The L2 building floor is clipped at the model facade. M1 retains its complete gate forecourt rectangles for simulation counting and routing. The blue gate-area shapes in the operations layer indicate model zones. [Hong Kong Sevens ticket map, March 2025](https://hksevens.com/assets/uploads/uploads/images/250312_KTS-Map-General-Ticket-app-v2.8.pdf) · [Hong Kong Government concert test arrangements, January 2025](https://www.news.gov.hk/chi/2025/01/20250116/20250116_120438_950.html)

For aisle 520, the row plan shows a centred rear aisle above two strips flanking the opening. Both modelled side flights rise to a common upper landing, and the front flight meets the entrance landing. The modelled gallery floor includes the recess visible opposite 520 in the L5 directory. The elevations and construction details still need a surveyed section. The [March 2025 HK7s upper-level map](https://hksevens.com/assets/uploads/uploads/images/250325-HK7s-2025-Map-one-pager.pdf) confirms the public number. A [second January 2025 interior photograph by 任晏延](https://commons.wikimedia.org/wiki/File:Inside_the_Kai_Tak_stadium_(1).jpg) shows the seating, stair nosings and handrails elsewhere on the upper stand. Its camera position does not identify the 520 portal.

To rebuild the near-view chair prototype, run Blender in background mode on the original stadium with `--python m1_venue/export_seat_mould.py`. The export uses the orientation recorded in `seats.bin`. Build the transfer network before exporting the aisle GLB. The separately modelled 520 flights and landings come from the public floor mesh, so the aisle GLB omits its old single flight.
