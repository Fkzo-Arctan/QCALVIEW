# QCALVIEW - Current limitations

This document describes the main technical constraints and known limitations of QCALVIEW 40.60. It applies to the public core plugin for QGIS 3.44.x (Qt5) and QGIS 4.x (Qt6).

Version 40.60 introduces native 3D geometry support, revised terrain representation, unified terrain intersection calculations and an optional module architecture. These improvements do not remove the need to validate visual simulations against the input data and intended use.

## Coordinate reference systems

QCALVIEW performs distance, azimuth, elevation and projection calculations in the working coordinate space. Use a suitable projected project CRS with metric units, for example EPSG:2154 (RGF93 / Lambert-93) in mainland France.

Source viewpoint and vector layers may use another correctly declared CRS, including EPSG:4326, where supported coordinate transformations are available. Incorrect CRS definitions or a working CRS with angular units can produce incorrect distances, offsets or projected positions.

## Georeferencing and source data

The accuracy of the visual simulation depends on the accuracy and consistency of its input data. Check the following before rendering:

- Project, vector layer and raster coordinate reference systems.
- Camera position, orientation, field of view and projection type.
- Terrain and surface model georeferencing, coverage and resolution.
- Elevation units, vertical datums and geometry positions.
- Alignment between the photograph or panorama and its associated viewpoint.

Photographic calibration errors and inaccurate source coordinates directly affect the position and apparent scale of projected objects. A visually convincing alignment alone does not establish positional accuracy.

## Absolute altitude and vertical references

Camera elevation can be interpreted as terrain elevation plus camera height, or as an absolute elevation. Native geometry Z coordinates and attribute-based elevations must also be interpreted according to their selected elevation mode.

QCALVIEW does not infer a vertical datum from a horizontal CRS and does not perform automatic geoid, QNH or other vertical datum transformations. Use the QGIS project vertical CRS or an explicitly configured vertical CRS, as appropriate.

- Verify that camera, terrain, surface and geometry elevations use compatible units and vertical references.
- Distinguish absolute elevations from heights above ground before applying offsets or extrusions.
- Treat elevation comparisons involving an unspecified vertical datum as indicative only.
- Check Z values and elevation attributes for missing, invalid or inconsistent values.

## Images and memory usage

The compressed size of a JPEG, PNG or WebP file does not represent the memory required after decoding. A 12,000 x 6,000 pixel image alone requires about 275 MiB as an uncompressed four-channel, 8-bit image, before additional rendering buffers and processing copies.

Interactive previews may use lower-resolution image proxies. Large photographs and panoramas can still increase memory consumption during loading, rendering and export. Use a working resolution appropriate to the task.

The monoplotting magnifier relies on local native-resolution image regions. Availability depends on the image codec and its support for safe rectangular-region reading (`ClipRect`).

## Terrain and surface models

An appropriate georeferenced terrain raster must be explicitly selected in QCALVIEW before rendering. Loading a raster in the QGIS project is not sufficient.

In version 40.60, terrain draping uses the DTM, while a separate DSM containing surface elevations can be used for occlusion. Relative-height rasters, such as normalised surface models, must be explicitly converted to surface elevations before use as a DSM.

Large or high-resolution terrain datasets can increase loading time, terrain intersection costs, memory consumption and export time. Although sampling intervals down to 0.5 m are supported, fine sampling over large extents may be expensive. Adaptive rendering and safety limits may coarsen the requested sampling interval.

Check raster coverage, NoData areas, vertical references and the suitability of the sampling interval. Interpolation and increased sampling density cannot recover terrain detail absent from the source data.

## Native 3D geometries and extrusion

Version 40.60 supports native per-vertex Z coordinates, absolute and terrain-relative elevations, attribute-based elevation and several extrusion modes. Supported QGIS elevation and 3D view settings can also be inherited.

The resulting projection depends on the geometry, its selected altitude mode and its extrusion settings. Check the following on representative features:

- Native Z values and their interpretation as absolute or relative elevations.
- Elevation attributes and expressions, including missing or non-numeric values.
- Positive, negative and terrain-reaching extrusions.
- Complex polygons, holes, multipart geometries and vertical faces.
- Consistency between QGIS layer settings, projected symbology and the intended geometry.

Inheritance of supported QGIS settings does not imply full reproduction of the QGIS 3D renderer, its materials or every possible 3D symbol configuration.

Dense vector layers and complex extruded features may increase rendering time and memory use. Filter the working extent or simplify a copy of the input data where appropriate, without removing detail required for the simulation.

## Projection modes

### Pinhole / rectilinear

Pinhole rendering remains the most mature projection workflow. Use a projection type and field of view consistent with the source photograph.

### Cylindrical and equirectangular

Both panoramic projection modes are supported. Version 40.60 shares terrain intersection calculations across pinhole, cylindrical and equirectangular projections, but complex panoramic scenes still require particular attention to:

- Geometry placement across wide fields of view and the +/-180° panorama seam.
- Object scale, depth ordering and terrain or surface occlusion.
- Extruded and native 3D geometries crossing the panorama seam.
- Dense raster overlays and schematic representations.
- Consistency between previews and high-resolution exports.

Check panoramic results visually before delivery or publication. A unified terrain calculation does not guarantee identical rendering behaviour in every projection or scene configuration.

## Relief representation, occlusion and visibility

Terrain representation and terrain occlusion are controlled independently in 40.60. The available relief modes are None, Opaque, Wireframe, Edges only and Skyline.

Wireframe spacing affects the density of the displayed grid. Interpolation between DEM cells reduces stepping artefacts but does not increase the accuracy of the underlying terrain model. Edges only represents the terrain silhouette and visible depth discontinuities; Skyline displays the terrain-sky boundary. These modes are visual representations and should not be interpreted as dedicated geomorphological ridge extraction tools.

Occlusion results depend on terrain and surface model accuracy, sampling resolution, geometry complexity and depth precision. A DSM only represents obstacles captured in its source data. Missing, outdated or insufficiently resolved obstacles can affect visibility results.

For critical applications, check projected objects in front of and behind known obstacles, ground-level overlays, extruded surfaces and partially transparent features. Compare results with independent GIS visibility calculations or field observations where appropriate.

QCALVIEW visual occlusion is not a substitute for a dedicated regulatory visibility study without appropriate verification.

## SVG and schematic patterns

QCALVIEW can use SVG artwork for schematic vegetation, infrastructure and other repeated motifs. Depending on the rendering path, SVG elements may undergo rasterisation or resampling.

Very small symbols may lose sharpness, while dense patterns can increase memory use and rendering time. Schematic symbols are representations rather than photorealistic models. Their scale, orientation and visual suitability should be checked for the intended output.

## Interactive viewer and Multi-View

Interactive display is optimised for responsive calibration and visualisation, rather than always reproducing final export quality at full source resolution.

Multi-View supports up to four simultaneous viewpoint viewers. Each viewer retains its own temporary camera state, while shared-scene changes are propagated through coordinated rendering. Large scenes and multiple high-resolution photographs may increase memory use and refresh time.

Some updates may require an explicit refresh. Interactive proxies can differ in sharpness from the final export. Before exporting, check the active viewpoint, its camera parameters and whether styles are applied to the project or the current viewpoint.

Save the relevant viewpoint states and the QGIS project to retain the intended Multi-View configuration. Calibration trial viewpoints are separate from the original viewpoint and should not be mistaken for validated camera positions.

## Exports

High-resolution exports can require substantially more memory and processing time than interactive previews. Test complex scenes at an intermediate output resolution before producing very large final images.

Compare exported results with the intended active view, especially when using panoramic projections, vertical offsets, native 3D geometries, complex schematic patterns, raster draping and terrain or surface occlusion.

Photo metadata and EXIF export depend on optional Pillow support. Verify the interpretation of camera elevation and the associated vertical reference before using exported metadata for further calculations.

## Optional modules and experimental tools

The standard 40.60 release includes a module manager. Optional tools, including Processing tools, are distributed separately and are not part of the standard core installation.

Some advanced internal tools remain restricted in the public build. The availability of optional or experimental functionality depends on the installed modules and their compatibility with the current QCALVIEW and QGIS versions.

Install modules only from trusted sources, as they execute Python code within QGIS. Validate optional workflows separately from the core plugin before relying on them in production.

## Migration from earlier releases

Version 40.60 migrates previously saved Transparent (occlusion) settings to None with terrain occlusion enabled. Legacy ridgeline and upper-edge settings are migrated to Edges only. The resulting lines may differ because the revised mode detects visible depth discontinuities.

Existing height modes retain their original interpretation. Terrain-based elevation handling is enabled by default for new projects.

Before migrating an existing project, keep a backup and verify camera calibration, viewpoint switching, layer styling, altitude interpretation, extrusion settings, terrain and surface occlusion, and consistency between previews and exports. Check panorama seams where relevant.

## Performance and compatibility

QCALVIEW is a QGIS/Python plugin, not a GPU-native real-time rendering engine. Performance depends on image and export resolution, terrain extent and resolution, feature count, geometry complexity, symbol density, projection mode, occlusion settings and the number of open viewers.

Large scenes may require simplified working data, reduced preview resolution or more appropriate terrain sampling. NumPy is required, GDAL is used for terrain workflows and Pillow is optional for image metadata and EXIF export.

The declared QGIS 3.44.x / Qt5 and QGIS 4.x / Qt6 compatibility does not guarantee that every operating system, QGIS build, dataset or optional module has been tested. Validate representative workflows in the target environment.

## Production use

QCALVIEW should not be considered certified measurement software solely on the basis of plugin output. The operator remains responsible for validating camera calibration, source data, vertical references, projected feature placement, visibility, apparent scale and final exported documents.

Visual simulations should be reviewed before use in professional, contractual, regulatory or public-facing material. For critical applications, use appropriate independent checks and document the assumptions, input data and calibration parameters.

## Reporting issues

When reporting an issue, provide the following information where possible:

- QCALVIEW version and installed optional modules.
- QGIS version, operating system and relevant Python traceback or QGIS log.
- Projection mode, project CRS and vertical reference.
- Photograph dimensions and selected viewpoint settings.
- Terrain and surface model type, resolution and sampling interval.
- Affected layer and geometry type, altitude and extrusion settings.
- Relief representation and occlusion settings.
- Number of active viewers and whether the issue occurs in preview, export or both.
- Steps to reproduce the issue, screenshots and a minimal test project where possible.

Report reproducible issues through the [GitHub issue tracker](https://github.com/Fkzo-Arctan/QCALVIEW/issues). Remove confidential project data before sharing test files.

See the [README](../README.md) and [Changelog](../CHANGELOG.md) for the current release scope and changes.
