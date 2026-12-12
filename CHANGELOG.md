# QCALVIEW Changelog

All notable changes to the public releases of QCALVIEW are documented here.

## 40.61
### Fixed

- Fixed incorrect Z-coordinate handling in cylindrical and equirectangular projections.
- Fixed viewpoint style display issues when applying QCALVIEW styles to GeoPackage layers.

## 40.60
### Added

- Native Z-coordinate support for projected 3D vector geometries, including per-vertex elevations.
- Absolute and terrain-relative geometry elevation modes, with attribute-based elevation options.
- Upward, downward, signed and terrain-reaching extrusion modes, as well as non-extruded surfaces.
- Support for inheriting compatible QGIS elevation and 3D view settings, including field- and expression-based extrusion settings.
- Viewpoint duplication for calibration trials, with persistent GeoPackage storage and the ability to move trial viewpoints directly on the QGIS map.
- Integrated module manager for installing and managing optional complementary tools separately from the core plugin.
- Project-wide and viewpoint-specific projected-layer styling.

### Changed

- Independent controls for terrain representation and terrain occlusion.
- Revised relief display modes: None, Opaque, Wireframe, Edges only and Skyline.
- Unified terrain intersection calculations across pinhole, cylindrical and equirectangular projections.
- Improved terrain wireframe rendering through interpolation between DEM cells and adjustable grid spacing in metres.
- Improved terrain silhouette, visible depth discontinuity and skyline representations.
- Separate DTM and DSM workflows: the DTM controls terrain draping, while a DSM containing surface elevations can be used for occlusion.
- Improved coordination between selected QGIS camera features, the active viewpoint viewer and the QCALVIEW control panel.
- Composite exports reflect the active photograph, viewpoint and visual state.
- Supported QGIS 2D layer symbology supplies line and fill styles for projected geometries; opacity is applied once to visible solid-colour surfaces.
- Terrain-based elevation handling is enabled by default for new projects.

### Fixed

- Qt5/Qt6 enum compatibility for viewpoint trial creation and map interaction.
- Log recoverable exceptions in project state, rendering, viewpoint notifications and module status.
- Replace string-based rendering pass identifiers with named integer identifiers without changing rendering behaviour.

### Compatibility and migration

- Targets QGIS 3.44.x (Qt5) and QGIS 4.x (Qt6).
- Existing Transparent (occlusion) settings are migrated to None with terrain occlusion enabled.
- Legacy ridgeline and upper-edge settings are migrated to Edges only. The resulting lines may differ because this mode detects visible depth discontinuities.
- Existing height modes retain their original interpretation.
- Optional Processing tools are distributed separately. Install modules only from trusted sources, as they execute Python code within QGIS.
- NumPy is required, GDAL is used for terrain workflows and Pillow remains optional for photo metadata and EXIF export.
- Verify existing project calibration, vertical references, terrain occlusion, panoramic seams and preview/export consistency before production use.

## 40.22

### Multi-View and rendering

- Up to four simultaneous viewpoint viewers in an integrated Quad View or independent windows.
- Independent temporary camera state in each viewer, including several views of the same viewpoint.
- Active-view synchronisation with the QCALVIEW control panel.
- Automatic propagation of projected-layer and viewpoint geometry changes to open viewers.
- Camera-only edits, including azimuth, pitch, roll, field of view and offsets, refresh only the active viewer.
- Shared sequential rendering coordinator to avoid concurrent renderer instances.
- Bounded shared photo cache and retained camera-keyed geometry/overlay caches across viewer context switches.
- Lightweight secondary renders for shared-scene changes followed by automatic high-quality refinement.
- Background refinement avoids a second full-resolution panorama render, reducing peak memory use with raster draping.
- Compact Quad View interface with hidden information side panels and simplified per-view controls.
- Per-viewer Save viewpoint state command for saving camera parameters and visual settings.
- Multi-View session persistence in the QGIS project.
- Seam-safe panoramic 2.5D wall projection for lines and polygon extrusions; filled walls follow the projected path across the +/-180° panorama seam.

### Terrain rasters

- DEM/DSM selector accepts valid georeferenced, single-band numeric rasters regardless of filename, QGIS DEM heuristics or elevation range, including constant terrain.
- Show all rasters remains available for other raster layers. Verify that a raster contains elevation measurements before using it as terrain.
- Terrain sampling supports a minimum spacing of 0.5 m and arbitrary values from 0.5 to 2,000 m, with a default of 25 m for new settings. Previously saved values are retained.
- Sampling presets: 0.5, 1, 2, 2.5, 5, 10, 20, 25, 50, 100, 150, 200, 500, 1,000 and 2,000 m.
- Radial sampling for relief masks also supports a minimum spacing of 0.5 m, reduced from 1 m.
- Adaptive rendering and safe-mode limits may coarsen the requested sampling spacing to safeguard expensive renders, especially with fine-resolution LiDAR DSMs.

### Absolute camera altitude and vertical reference

- Absolute altitude option alongside Alt./Z, stored per viewpoint in the `qcv_altabs` field.
- Direct camera elevation can be used instead of adding camera height to terrain elevation.
- Configurable project vertical CRS or dedicated vertical CRS for QCALVIEW.
- Elevation comparisons depend on the validity of the vertical references, without implicit datum conversion.
- Export metadata distinguishes absolute altitude from relative camera height; an explicitly defined elevation is not arbitrarily written to the EXIF GPSAltitude field.

### Fixes and compatibility

- QCALVIEW translations are scoped to plugin components, preventing the global Qt translator from interfering with native QGIS menus and context actions.
- Updated French translation catalogue.
- This public release builds on version 40.21.
- Native validation on QGIS 3.44 and QGIS 4.x under Windows is recommended before production use.

## 40.21

- Raster draping on a DEM.
- Magnifier for the monoplotting tool.
- Apply QCALVIEW styles to QGIS layers.
- Revised theme handling.
- Transition from experimental to stable release status.
