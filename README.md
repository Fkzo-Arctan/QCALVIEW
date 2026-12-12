# QCALVIEW

[![Latest GitHub release](https://img.shields.io/github/v/release/Fkzo-Arctan/QCALVIEW?label=Release&logo=github&color=0969da)](https://github.com/Fkzo-Arctan/QCALVIEW/releases/latest)
[![QGIS 3.44 and 4.x](https://img.shields.io/badge/QGIS-3.44%20%7C%204.x-589632?logo=qgis&logoColor=white)](https://plugins.qgis.org/plugins/QCALVIEW/)
[![GNU GPL v3 or later](https://img.shields.io/badge/License-GPL%20v3%2B-6049a4)](LICENSE)
[![Documentation in English and French](https://img.shields.io/badge/Docs-EN%20%7C%20FR-00796b)](https://qcalview.com/DOCS/)

<a href="https://qcalview.com/"><img align="right" src="docs/images/qcalview-banner.webp" width="27%" alt="QCALVIEW showing a terrain grid and proposed developments over a landscape photo"></a>

**QCALVIEW displays your project’s vector layers in perspective from a viewpoint you choose on the QGIS map.**

Explore the terrain and your **3D geometries** without a photo or background image. Move the viewpoint or edit a feature in QGIS to see how its apparent size and visibility change. Use these perspectives to compare alternatives or create illustrations that complement your maps.

You can also use the projected features to **align and georeference photos and panoramas**. Fine-tune the camera position, orientation and field of view in QGIS until the features line up with landmarks in the image. Reuse these settings in your **3D software** to reproduce the same viewpoint and framing.

<br clear="right">

## Install

In QGIS, open **Plugins → Manage and Install Plugins**, search for **QCALVIEW** and click **Install Plugin**.

To install [QCALVIEW 40.61](https://github.com/Fkzo-Arctan/QCALVIEW/releases/tag/v40.61) manually, download [QCALVIEW-40.61.zip](https://github.com/Fkzo-Arctan/QCALVIEW/releases/download/v40.61/QCALVIEW-40.61.zip) and choose **Install from ZIP** in the same window.

## Explore your data in perspective

1. **Prepare your QGIS project.** Use a projected coordinate system in metres. Load a point layer for your viewpoints, an elevation raster and the vector layers you want to display.
2. **Select the terrain.** In QCALVIEW, choose your elevation raster under **Relief → DEM/DSM raster**. This step is required for previews and exports.
3. **Choose a viewpoint.** In **Image / Viewpoint**, select a point and choose **Schematic view**. Add your 2D or 3D vector layers under **Projected layers**.
4. **Explore the view.** In **Calibration**, set the projection, observer height, orientation and field of view. Enable **Terrain occlusion** to see which features the terrain hides.
5. **Compare viewpoints.** Use **Multi-View** to compare up to four views. Save the viewpoints to keep their settings or choose **Export** to create an image.

**Optional photo calibration.** Load a photo or panorama in **Image / Viewpoint**. To refine the camera position while keeping the original viewpoint, choose **Duplicate as trial…** and then **Move trial on map**. In **Calibration**, adjust the camera angles and field of view and check the alignment across the image.

## What's new in 40.61

- Fixed incorrect Z-coordinate handling in cylindrical and equirectangular projections.
- Fixed viewpoint style display issues when applying QCALVIEW styles to GeoPackage layers.

## Requirements and help

QCALVIEW supports QGIS 3.44.x (Qt5) and 4.x (Qt6). It uses NumPy and GDAL. Pillow is optional for photo metadata and EXIF export.

[English guide](docs/USER_MANUAL_EN.md) · [Guide en français](docs/USER_MANUAL_FR.md) · [Limitations](docs/limitations.md) · [Changelog](CHANGELOG.md) · [Report an issue](https://github.com/Fkzo-Arctan/QCALVIEW/issues)

---

Developed by **Fabrice Kerzerho** · [ArcTan°](https://arctan.fr) · [qcalview.com](https://qcalview.com/) · [Contact](mailto:contact@arctan.fr)

© 2026 Fabrice Kerzerho — ArcTan° · [GNU GPL v3 or later](LICENSE) · [Attribution](NOTICE) · [Trademarks](TRADEMARKS.md)
