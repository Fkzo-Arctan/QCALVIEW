# QCALVIEW 40.60

**Visual simulation & geomatics for QGIS - ArcTan°**

QCALVIEW is an open-source plugin for photographic viewpoint calibration and projection of georeferenced vector and raster layers into an observer-based view. It supports rectilinear, cylindrical and equirectangular projections, terrain and surface occlusion, schematic visualisation and image export.

Release 40.60 targets QGIS 3.44 (Qt5) and QGIS 4.x (Qt6). A suitable metric projected CRS and an explicitly selected terrain raster are required for rendering. NumPy is required in the QGIS Python environment; GDAL is used for terrain workflows. Pillow is optional for photo metadata and EXIF export. Optional add-ons, including Processing tools, are installed separately; only install add-ons from trusted sources, as they execute Python code in QGIS.

- [Official website and documentation](https://qcalview.com)
- [Source code](https://github.com/Fkzo-Arctan/QCALVIEW)
- [Report an issue](https://github.com/Fkzo-Arctan/QCALVIEW/issues)
- [Official QGIS plugin repository](https://plugins.qgis.org/plugins/QCALVIEW/)

## Installation

In QGIS, open **Plugins > Manage and Install Plugins**. Install QCALVIEW from the official QGIS plugin repository once it is published, or use **Install from ZIP** to install this package locally.

## Nouveautés et utilisation

Extension QGIS pour caler des images et projeter des données géoréférencées. La version 40.60 est destinée à QGIS 3.44 et 4.x.

Les géométries comportant des Z natifs peuvent être projetées à partir de leurs altitudes par sommet, en mode absolu ou relatif au terrain. Les modes d'altitude par attribut et d'extrusion (vers le haut, vers le bas, selon le signe, jusqu'au terrain ou sans extrusion) permettent de représenter les volumes selon les paramètres de la couche. Vérifiez la référence verticale, les unités et la validité des Z avant le rendu.

## Relief

- **Aucun** garde la photographie et les couches projetées. La case **Occultation par le relief** permet de masquer les parties cachées des couches.
- **Opaque** remplit la surface visible du terrain.
- **Wireframe** projette sur le terrain une grille espacée en mètres. La photo reste visible entre les traits.
- **Arêtes seulement** superpose la silhouette et les ruptures de profondeur visibles sur le terrain.
- **Ligne d’horizon** superpose uniquement la limite relief–ciel.

Les trois projections, PINHOLE, EQUIRECTANGULAR et CYLINDRICAL, utilisent le même calcul d’intersection avec le terrain. L’interpolation entre les cellules du MNT limite les marches dans le filaire. L’espacement des mailles règle la densité du tracé. Le MNT détermine le drapage. Si un MNS séparé fournit des altitudes de surface, il sert au masquage. Les rasters de hauteurs relatives nécessitent une conversion explicite en altitudes de surface.

Les projets précédemment enregistrés en *Transparent (occlusion)* s’ouvrent en *Aucun* avec l’occultation active. Les anciens réglages *Lignes de crête* et *Arêtes supérieures* sont repris en *Arêtes seulement*. La forme des tracés peut changer, car ce mode repère les ruptures visibles en profondeur.

## Calage et projections

**Ouvrir le PDV sélectionné** charge le point sélectionné dans la couche caméra. La sélection reste disponible dans QGIS. Quand vous changez de PDV dans la visionneuse active, le panneau principal reprend la photo et les paramètres de ce PDV. **Dupliquer comme essai** crée un GeoPackage à la première duplication et ajoute les copies suivantes dans la même couche d’essais. **Déplacer l’essai sur la carte** déplace la copie. La Multi-vue permet de comparer les cadrages existants. Enregistrez le projet QGIS pour conserver aussi la configuration visuelle des essais.

Le style d’une couche projetée peut être appliqué au projet ou au PDV courant. Le mode d’extrusion **Sens donné par le signe de l’attribut** accepte une montée positive, une descente négative et une surface à zéro. Les modes de hauteur hérités gardent leur interprétation. L’export composite courant affiche le PDV, la photo et l’état courant utilisé.

Avec **QGIS — Hériter d’Élévation / Vue 3D**, le résumé signale une extrusion définie par un champ ou une expression. La symbologie 2D fournit le tracé et les aplats. Sur les faces de couleur unie, l’opacité du style s’applique une fois à la surface visible de la couche. Les nouveaux projets démarrent avec **Utiliser le MNT/MNS pour les altitudes** activé.

## Vérifications avant utilisation sur un projet de production

Vérifier sur une copie du projet la reprise des anciens modes de relief, le passage entre deux PDV et la concordance entre aperçu et export. Pour l’occultation, contrôler un trait et un volume devant et derrière un obstacle, la superposition du plan masse au sol, des façades opaques et deux objets partiellement transparents. Rejouer le test avec et sans MNS séparé, dans les trois projections et sur le raccord d’un panorama 360°.

## Installation et licence

Installez QCALVIEW depuis le dépôt officiel des extensions de QGIS après sa publication, ou installez cette archive ZIP depuis le gestionnaire d’extensions de QGIS. Les modules complémentaires, dont les outils Processing, sont gérés séparément. N’installez que des modules provenant de sources fiables. NumPy est requis ; GDAL est utilisé pour les traitements du relief et Pillow est facultatif pour les métadonnées photographiques et l’export EXIF. Code sous GNU GPL-3.0-or-later. Voir `LICENSE`, `NOTICE` et `TRADEMARKS.md`. Site officiel : https://qcalview.com.
