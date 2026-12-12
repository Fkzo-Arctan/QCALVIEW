<p align="center">
  <img src="docs/images/qcalview-banner.webp" alt="QCALVIEW - Overlay photos and georeferenced GIS data" width="100%">
</p>

# QCALVIEW | 40.61

**Visual Simulation & Geomatics for QGIS**

QCALVIEW is an open-source QGIS plugin developed by **Fabrice Kerzerho - ArcTan°** for photographic viewpoint calibration, visual simulation, projected GIS overlays and landscape visualisation directly within QGIS.

It connects georeferenced photographs and panoramas with GIS data, enabling users to assess spatial relationships, terrain visibility and proposed developments from an observer's viewpoint.

- Project: https://qcalview.com
- ArcTan°: https://arctan.fr
- [Official QGIS plugin repository](https://plugins.qgis.org/plugins/QCALVIEW/)
- [GitHub releases](https://github.com/Fkzo-Arctan/QCALVIEW/releases)
- [Report an issue](https://github.com/Fkzo-Arctan/QCALVIEW/issues)
- Contact: contact@arctan.fr

## Main features

- Photographic viewpoint calibration: camera position, elevation, azimuth, pitch, roll and field of view.
- Rectilinear (pinhole), cylindrical and equirectangular projections, including panoramic workflows.
- Projection of georeferenced vector and raster layers, schematic symbols and extruded geometries onto photographs.
- Terrain draping, relief representation and occlusion using digital terrain and surface models.
- Multi-View: compare up to four viewpoint viewers in independent windows or an integrated Quad View.
- Viewpoint-specific visual settings and composite image export.
- Interactive calibration aids and monoplotting tools.

## What's new in 40.61

This local test build was modified on 12 December 2026 from QCALVIEW 40.60. It fixes missing vertical faces such as facades, doors, windows and balcony railings in cylindrical and equirectangular previews and exports.

Non-extruded PolygonZ surfaces using absolute or terrain-relative vertex elevations keep distinct vertices along vertical edges. The triangulator selects the coordinate plane with the largest projected area and returns triangle indices into the original 3D face. The panorama cache accounts for changes to resolved elevations. PINHOLE, terrain footprints and extrusion settings keep their existing behavior.

To check the change, use the same viewpoint and a field of view of 60° × 40° in PINHOLE, CYLINDRICAL and EQUIRECT. Disable the full 360° option for the narrow EQUIRECT view. Then test a full panorama and switch back to PINHOLE.

## Compatibility and reliability fixes

- Qt5/Qt6 enum compatibility fixes for viewpoint trial creation and map interaction.
- Recoverable exceptions are logged instead of silently discarded in selected workflows.
- Explicit rendering pass identifiers avoid false hardcoded-password warnings without changing rendering logic.

## What's new in 40.60

### Native 3D geometries and elevation

Geometries with native Z coordinates can be projected using their vertex elevations, interpreted as absolute heights or heights relative to the terrain. Attribute-based elevation and extrusion options support upward, downward, signed and terrain-reaching extrusions, as well as non-extruded surfaces.

QCALVIEW can also inherit supported QGIS elevation and 3D view settings. The 2D layer symbology supplies line and fill styles. Always check vertical references, units and Z values before rendering.

### Terrain representation and occlusion

Relief representation and terrain occlusion are now controlled independently. Available display modes include:

| Mode | Purpose |
| --- | --- |
| None | Retain the photograph and projected layers without drawing the terrain surface. |
| Opaque | Fill the visible terrain surface. |
| Wireframe | Overlay a terrain grid with adjustable spacing in metres. |
| Edges only | Display the terrain silhouette and visible depth discontinuities. |
| Skyline | Display only the terrain-sky boundary. |

Pinhole, cylindrical and equirectangular projections share terrain intersection calculations. Interpolation between DEM cells reduces stepping artefacts in wireframe rendering.

The DTM controls terrain draping; a separate DSM containing surface elevations can be used for occlusion. Relative-height rasters must be explicitly converted to surface elevations before use.

### Viewpoint calibration and trial management

Open a selected camera feature, duplicate a viewpoint as a calibration trial and move that trial on the map without changing the original viewpoint. Trial features are stored in a GeoPackage layer. Use Multi-View to compare alternative calibrations and save the QGIS project to retain their visual configuration.

Projected-layer styles can be applied at project level or to the current viewpoint. The composite export reflects the active photograph, viewpoint and visual state.

### Modular architecture

An integrated module manager allows complementary tools to be managed separately from the core plugin. Optional modules, including Processing tools, are not bundled with the standard installation. Install only trusted modules, as they execute Python code within QGIS.

## Multi-View

Up to four viewpoint viewers can be opened simultaneously. Each viewer retains an independent temporary camera state and can be assigned to a different viewpoint, or used to compare several calibrations of the same viewpoint.

The active viewer synchronises with the QCALVIEW control panel. Camera-only edits refresh that viewer, while shared-scene changes are propagated to the other views through coordinated rendering. Viewpoint states and Multi-View layouts can be saved in the QGIS project.

## Absolute camera altitude and vertical reference

Camera elevation may be interpreted as terrain elevation plus camera height, or as an absolute elevation. This setting is stored per viewpoint (`qcv_altabs`). Existing viewpoint layers may require the **Create QCALVIEW fields** command.

Use the QGIS project vertical CRS or an explicitly configured vertical CRS where appropriate. QCALVIEW does not infer a vertical datum from a horizontal CRS and does not perform geoid, QNH or other vertical datum transformations. Comparisons without a known vertical reference are indicative only.

## Compatibility and dependencies

| Component | Requirement |
| --- | --- |
| QGIS | 3.44.x (Qt5) or 4.x (Qt6) |
| NumPy | Required in the QGIS Python environment |
| GDAL | Used for terrain workflows |
| Pillow (PIL) | Optional; used for photo metadata and EXIF export |

**Rendering prerequisite:** explicitly select a suitable georeferenced terrain raster (DEM/DTM/DSM) in the plugin's relief settings. Merely loading a raster in QGIS is not sufficient. Use a suitable projected CRS with metric units; source layers may have other correctly declared coordinate systems where transformation is supported.

## Installation

In QGIS, open **Plugins > Manage and Install Plugins** and search for QCALVIEW in the official plugin repository.

For this local test build, choose **Install from ZIP** in the QGIS Plugin Manager and select `QCALVIEW-40.61.zip` directly. Restart QGIS after updating an existing installation. Check that QCALVIEW reports version 40.61.

## Migrating from 40.22

Previously saved *Transparent (occlusion)* settings are migrated to *None* with terrain occlusion enabled. Legacy ridgeline and upper-edge settings are migrated to the edges-only mode; the resulting lines may differ because this mode detects visible depth discontinuities.

Before using an existing project in production, verify calibration, viewpoint switching, terrain and surface occlusion, and consistency between preview and export. Check panorama seams and absolute elevations where relevant.

## Current limitations

Pinhole rendering remains the most mature projection workflow. Test cylindrical and equirectangular rendering on representative projects, especially for dense geometry, high-resolution images, complex terrain and panoramic seams. Large terrain models, photographs and vector layers may require substantial memory.

Visual simulations depend on the quality of the input data, camera calibration and vertical references. Verify results against appropriate control information before production use.

See [Current limitations](docs/limitations.md). Some advanced tools remain restricted in the public build.

## Documentation

- [Online documentation](https://qcalview.com/DOCS/#/)
- [English user manual](docs/USER_MANUAL_EN.md)
- [French user manual](docs/USER_MANUAL_FR.md)
- [Licensing notes](docs/LICENSING.md)
- [Changes in the 40.61 test build](#whats-new-in-4061)

## Licence

QCALVIEW is licensed under the [GNU GPL v3.0 or later](LICENSE). Copyright © 2026 Fabrice Kerzerho - ArcTan°.

Redistributions should retain the applicable attribution described in [NOTICE](NOTICE). QCALVIEW, ArcTan° and their associated logos and visual identity are subject to the [trademark policy](TRADEMARKS.md).
