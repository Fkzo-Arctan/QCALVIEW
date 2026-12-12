# QCALVIEW

[![Latest GitHub release](https://img.shields.io/github/v/release/Fkzo-Arctan/QCALVIEW?label=Release&logo=github&color=0969da)](https://github.com/Fkzo-Arctan/QCALVIEW/releases/latest)
[![QGIS 3.44 and 4.x](https://img.shields.io/badge/QGIS-3.44%20%7C%204.x-589632?logo=qgis&logoColor=white)](https://plugins.qgis.org/plugins/QCALVIEW/)
[![GNU GPL v3 or later](https://img.shields.io/badge/License-GPL%20v3%2B-6049a4)](LICENSE)
[![Documentation in English and French](https://img.shields.io/badge/Docs-EN%20%7C%20FR-00796b)](https://qcalview.com/DOCS/)

<a href="https://qcalview.com/"><img align="right" src="docs/images/qcalview-banner.webp" width="27%" alt="QCALVIEW showing a terrain grid and proposed developments over a landscape photo"></a>

**QCALVIEW displays your project’s vector layers in perspective from a viewpoint you choose on the QGIS map.**

Use this view to **align and georeference photos and panoramas**. Fine-tune the camera position, orientation and field of view directly in QGIS until the projected features line up with landmarks in the image.

Reuse these camera settings in your **3D software** to recreate the same viewpoint and framing.

<br clear="right">

## Install

In QGIS, open **Plugins → Manage and Install Plugins**, search for **QCALVIEW** and click **Install Plugin**.

To install [QCALVIEW 40.61](https://github.com/Fkzo-Arctan/QCALVIEW/releases/tag/v40.61) manually, download [QCALVIEW-40.61.zip](https://github.com/Fkzo-Arctan/QCALVIEW/releases/download/v40.61/QCALVIEW-40.61.zip) and choose **Install from ZIP** in the same window.

## Calibrate a photo or panorama

1. **Prepare your QGIS project.** Use a projected coordinate system in metres. Load a point layer for your viewpoints, an elevation raster and vector layers showing features you can identify in the image.
2. **Select the terrain.** In QCALVIEW, choose your elevation raster under **Relief → DEM/DSM raster**. This step is required for previews and exports.
3. **Set the viewpoint.** In **Image / Viewpoint**, select the point representing the camera position and load your photo or panorama. Add your vector layers under **Projected layers**.
4. **Match the image.** In **Calibration**, choose the projection and adjust the camera height, azimuth, pitch, roll and field of view. Check the alignment across the whole image.
5. **Save the viewpoint.** Use the saved camera settings to set up your 3D scene. To save the image with the projected layers, choose **Export**.

To try a different camera position without moving the original viewpoint, choose **Duplicate as trial…** and then **Move trial on map**.

## What's new in 40.61

- Fixed incorrect Z-coordinate handling in cylindrical and equirectangular projections.
- Fixed viewpoint style display issues when applying QCALVIEW styles to GeoPackage layers.

## Requirements and help

QCALVIEW supports QGIS 3.44.x (Qt5) and 4.x (Qt6). It uses NumPy and GDAL. Pillow is optional for photo metadata and EXIF export.

[English guide](docs/USER_MANUAL_EN.md) · [Guide en français](docs/USER_MANUAL_FR.md) · [Limitations](docs/limitations.md) · [Changelog](CHANGELOG.md) · [Report an issue](https://github.com/Fkzo-Arctan/QCALVIEW/issues)

---

Developed by **Fabrice Kerzerho** · [ArcTan°](https://arctan.fr) · [qcalview.com](https://qcalview.com/) · [Contact](mailto:contact@arctan.fr)

© 2026 Fabrice Kerzerho — ArcTan° · [GNU GPL v3 or later](LICENSE) · [Attribution](NOTICE) · [Trademarks](TRADEMARKS.md)
