# -*- coding: utf-8 -*-

"""
QGIS Processing Toolbox Skript: WildlifeCorridorAssessment.py
Bewertung eines Wildökologischen Korridors (LCP & NLCC)
- Realistische Gesamtbreite (Links + Rechts) senkrecht zur geglätteten LCP-Achse
- Mittelwertbildung über ein konfigurierbares Messintervall (Standard: 10 m)
- Automatische Abstufung auf 'Undurchlässiger Korridorbereich (Barriere)' bei Siedlungsschnitt
- Hochperformante Raster-Voronoi-Segmentierung für optionale NLCC-Polygone
"""

import math
import numpy as np
from osgeo import gdal, ogr, osr
from scipy.ndimage import distance_transform_edt

from qgis.PyQt.QtCore import QCoreApplication, QVariant
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterRasterLayer,
    QgsProcessingParameterNumber,
    QgsProcessingParameterFeatureSink,
    QgsProcessingUtils,
    QgsCoordinateTransform,
    QgsFeature,
    QgsFeatureRequest,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsSpatialIndex,
    QgsWkbTypes,
    QgsFeatureSink,
    QgsGraduatedSymbolRenderer,
    QgsRendererRange,
    QgsLineSymbol,
    QgsFillSymbol,
    QgsGradientColorRamp,
    QgsGradientStop,
)


class WildoekologischerKorridorBewertung(QgsProcessingAlgorithm):
    INPUT_LCP = "INPUT_LCP"
    INPUT_NLCC = "INPUT_NLCC"
    INPUT_SETTLEMENT = "INPUT_SETTLEMENT"
    WIDTH_METHOD = "WIDTH_METHOD"
    SEGMENT_LENGTH = "SEGMENT_LENGTH"
    SAMPLE_INTERVAL = "SAMPLE_INTERVAL"
    TANGENT_WINDOW = "TANGENT_WINDOW"
    MAX_SIDE_DIST = "MAX_SIDE_DIST"
    CWD_CUTOFF = "CWD_CUTOFF"
    CREATE_POLYGONS = "CREATE_POLYGONS"
    CLASS_1_MAX = "CLASS_1_MAX"
    CLASS_2_MAX = "CLASS_2_MAX"
    CLASS_3_MAX = "CLASS_3_MAX"
    OUTPUT = "OUTPUT"
    OUTPUT_POLYGONS = "OUTPUT_POLYGONS"

    CLASS_LABEL_1 = "Undurchlässiger Korridorbereich (Barriere)"
    CLASS_LABEL_2 = "Teildurchlässiger Korridorbereich"
    CLASS_LABEL_3 = "Durchlässiger Korridorbereich"
    CLASS_LABEL_4 = "Ungestörter Korridorbereich"

    def tr(self, string):
        return QCoreApplication.translate("Processing", string)

    def createInstance(self):
        return WildoekologischerKorridorBewertung()

    def name(self):
        return "wildoekologischer_korridor_bewertung"

    def displayName(self):
        return self.tr("Bewertung Wildökologischer Korridor (LCP / NLCC)")

    def group(self):
        return self.tr("Lebensraumvernetzung")

    def groupId(self):
        return "lebensraumvernetzung"

    def shortHelpString(self):
        return self.tr(
            "Unterteilt den Optimalen Pfad (Least-Cost Path, LCP) in gleichmäßige Segmente "
            "und berechnet im angegebenen Messintervall (Standard: 10 m) die Korridorbreite "
            "aus dem Normierten Korridor (NLCC <= CWD Cutoff).\n\n"
            "Standardmethode: Senkrechte Gesamtbreite (Links + Rechts) entlang der geglätteten "
            "LCP-Achse, sodass auch bei asymmetrischem Verlauf realistische Breitenwerte entstehen. "
            "Alternativ stehen '2 × kürzester Kantenabstand' oder der einseitige Mindestabstand "
            "zur Auswahl.\n\n"
            "Schneidet ein LCP-Segment einen Siedlungskörper aus 'Siedlungsumhüllende', wird "
            "'Korridorbreite' automatisch auf 0 m gesetzt ('Undurchlässiger Korridorbereich "
            "(Barriere)'). Der ursprüngliche Wert bleibt im Attribut 'Breite_NLCC' erhalten."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT_LCP,
                self.tr("Optimaler Pfad (Least-Cost Path, LCP)"),
                [QgsProcessing.TypeVectorLine],
            )
        )

        self.addParameter(
            QgsProcessingParameterRasterLayer(
                self.INPUT_NLCC,
                self.tr("Normierter Korridor (Normalized Least-Cost Corridor, NLCC)"),
            )
        )

        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT_SETTLEMENT,
                self.tr("Siedlungsumhüllende (Siedlungskörper)"),
                [QgsProcessing.TypeVectorPolygon],
            )
        )

        self.addParameter(
            QgsProcessingParameterEnum(
                self.WIDTH_METHOD,
                self.tr("Berechnungsmethode für Korridorbreite"),
                options=[
                    self.tr("Gesamtbreite senkrecht zur Achse (Links + Rechts) – Standard"),
                    self.tr("2 × kürzester Abstand zur Kante (symmetrische Engstelle)"),
                    self.tr("Kürzester einseitiger Abstand zur Kante (bisherige Logik)"),
                ],
                defaultValue=0,
            )
        )

        self.addParameter(
            QgsProcessingParameterNumber(
                self.SEGMENT_LENGTH,
                self.tr("Segmentlänge (Meter)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=100.0,
                minValue=1.0,
            )
        )

        self.addParameter(
            QgsProcessingParameterNumber(
                self.SAMPLE_INTERVAL,
                self.tr("Messintervall für mittlere Korridorbreite (Meter)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=10.0,
                minValue=0.1,
            )
        )

        self.addParameter(
            QgsProcessingParameterNumber(
                self.TANGENT_WINDOW,
                self.tr("Glättungsfenster für Achsenrichtung je Seite (Meter)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=50.0,
                minValue=1.0,
            )
        )

        self.addParameter(
            QgsProcessingParameterNumber(
                self.MAX_SIDE_DIST,
                self.tr("Max. Suchdistanz je Seite bei Querschnittsmessung (Meter)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=1500.0,
                minValue=10.0,
            )
        )

        self.addParameter(
            QgsProcessingParameterNumber(
                self.CWD_CUTOFF,
                self.tr("Korridor-Breite (CWD Cutoff)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=20000.0,
                minValue=0.0,
            )
        )

        self.addParameter(
            QgsProcessingParameterBoolean(
                self.CREATE_POLYGONS,
                self.tr("NLCC-Korridorpolygone erzeugen und segmentieren"),
                defaultValue=True,
            )
        )

        # Standard-Grenzwerte auf Gesamtbreite (Links + Rechts) angepasst
        self.addParameter(
            QgsProcessingParameterNumber(
                self.CLASS_1_MAX,
                self.tr("Grenzwert Klasse 1: Undurchlässig (Barriere) bis (m)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=100.0,
                minValue=0.0,
            )
        )

        self.addParameter(
            QgsProcessingParameterNumber(
                self.CLASS_2_MAX,
                self.tr("Grenzwert Klasse 2: Teildurchlässig bis (m)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=300.0,
                minValue=0.0,
            )
        )

        self.addParameter(
            QgsProcessingParameterNumber(
                self.CLASS_3_MAX,
                self.tr("Grenzwert Klasse 3: Durchlässig bis (m) – darüber: Ungestört"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=600.0,
                minValue=0.0,
            )
        )

        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                self.tr("Bewerteter Korridor (LCP-Segmente)"),
                QgsProcessing.TypeVectorLine,
            )
        )

        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT_POLYGONS,
                self.tr("Bewerteter Korridor (NLCC-Polygone)"),
                QgsProcessing.TypeVectorPolygon,
                optional=True,
            )
        )

    def _build_settlement_index(self, settlement_source, lcp_source, lcp_crs, context, feedback):
        """
        Lädt die für den LCP relevanten Siedlungspolygone in den Ziel-CRS,
        validiert sie bei Bedarf und legt einen QgsSpatialIndex inkl. vorbereiteter
        Geometrie-Engines für schnelle Schnittprüfungen an.
        """
        settlement_crs = settlement_source.sourceCrs()
        settlement_transform = None
        if settlement_crs != lcp_crs:
            settlement_transform = QgsCoordinateTransform(
                settlement_crs, lcp_crs, context.transformContext()
            )

        req = QgsFeatureRequest()
        lcp_extent = lcp_source.sourceExtent()
        if not lcp_extent.isNull() and not lcp_extent.isEmpty():
            buffer_dist = 0.001 if lcp_crs.isGeographic() else 1.0
            req_rect = lcp_extent.buffered(buffer_dist)
            if settlement_crs != lcp_crs:
                ext_transform = QgsCoordinateTransform(
                    lcp_crs, settlement_crs, context.transformContext()
                )
                req_rect = ext_transform.transformBoundingBox(req_rect)
            req.setFilterRect(req_rect)

        s_index = QgsSpatialIndex()
        settlement_items = {}
        item_id = 1

        for s_feat in settlement_source.getFeatures(req):
            if feedback.isCanceled():
                break

            s_geom = s_feat.geometry()
            if s_geom is None or s_geom.isEmpty():
                continue

            if settlement_transform is not None:
                s_geom.transform(settlement_transform)

            if not s_geom.isGeosValid():
                s_geom = s_geom.makeValid()

            if s_geom is None or s_geom.isEmpty():
                continue

            idx_feat = QgsFeature(item_id)
            idx_feat.setGeometry(s_geom)
            s_index.addFeature(idx_feat)

            engine = None
            if s_geom.type() == QgsWkbTypes.PolygonGeometry:
                engine = QgsGeometry.createGeometryEngine(s_geom.constGet())
                if engine is not None:
                    engine.prepareGeometry()

            settlement_items[item_id] = (s_geom, engine)
            item_id += 1

        feedback.pushInfo(
            f"Siedlungsindex erstellt: {len(settlement_items)} relevante Siedlungspolygone geladen."
        )
        return s_index, settlement_items

    def _intersects_settlement(self, seg_geom, settlement_index, settlement_items):
        """Prüft, ob das LCP-Segment einen Siedlungskörper schneidet."""
        if not settlement_items:
            return False

        candidates = settlement_index.intersects(seg_geom.boundingBox())
        if not candidates:
            return False

        seg_abs = seg_geom.constGet()
        for cid in candidates:
            s_geom, engine = settlement_items[cid]
            if engine is not None:
                if engine.intersects(seg_abs):
                    return True
            else:
                if s_geom.intersects(seg_geom):
                    return True
        return False

    def _classify_width(self, width, intersects_settlement):
        """Ordnet die Bewertung anhand von Siedlungsschnitt und Klassengrenzen zu."""
        if intersects_settlement or width <= self.c1_max:
            return self.CLASS_LABEL_1
        if width <= self.c2_max:
            return self.CLASS_LABEL_2
        if width <= self.c3_max:
            return self.CLASS_LABEL_3
        return self.CLASS_LABEL_4

    def _compute_unit_normal(self, part_geom, total_len, global_dist, tangent_window, crs_transform):
        """Berechnet eine geglättete Einheitsnormale senkrecht zur gesamten LCP-Linie."""
        for win in (tangent_window, tangent_window * 0.4, 5.0, 1.0):
            d0 = max(0.0, global_dist - win)
            d1 = min(total_len, global_dist + win)
            if (d1 - d0) < 1e-3:
                continue

            g0 = part_geom.interpolate(d0)
            g1 = part_geom.interpolate(d1)
            if g0 is None or g0.isEmpty() or g1 is None or g1.isEmpty():
                continue

            p0 = g0.asPoint()
            p1 = g1.asPoint()
            if crs_transform is not None:
                p0 = crs_transform.transform(p0)
                p1 = crs_transform.transform(p1)

            tx = p1.x() - p0.x()
            ty = p1.y() - p0.y()
            norm = math.hypot(tx, ty)
            if norm > 1e-6:
                return -ty / norm, tx / norm
        return None

    def _raycast_distance(self, px, py, dx, dy, step_dists, corridor_mask, gt, rows, cols):
        """
        Misst vektorisiert den Abstand vom Punkt (px, py) entlang (dx, dy) bis zum
        ersten Verlassen der Korridor-Maske (NLCC <= CWD Cutoff) bzw. des Rasterrands.
        """
        xs = px + step_dists * dx
        ys = py + step_dists * dy

        col_idx = np.floor((xs - gt[0]) / gt[1]).astype(np.int64)
        row_idx = np.floor((ys - gt[3]) / gt[5]).astype(np.int64)

        in_bounds = (col_idx >= 0) & (col_idx < cols) & (row_idx >= 0) & (row_idx < rows)
        in_corridor = np.zeros(step_dists.shape, dtype=bool)
        if np.any(in_bounds):
            in_corridor[in_bounds] = corridor_mask[row_idx[in_bounds], col_idx[in_bounds]]

        outside = np.flatnonzero(~in_corridor)
        if outside.size == 0:
            return float(step_dists[-1])
        first_out = int(outside[0])
        if first_out == 0:
            return 0.0
        return float(0.5 * (step_dists[first_out - 1] + step_dists[first_out]))

    def _sample_corridor_width(
        self,
        part_geom,
        total_len,
        seg_start_dist,
        actual_len,
        sample_interval,
        tangent_window,
        step_dists,
        width_method,
        corridor_mask,
        dist_arr,
        gt,
        rows,
        cols,
        crs_transform,
    ):
        """
        Ermittelt die Korridorbreite entlang des Segments im angegebenen Meter-Intervall
        (inkl. Start- und Endpunkt) und liefert:
        (Mittelwert, Mittel_Links, Mittel_Rechts, Min_Seite, Min_Gesamt, Max_Gesamt, Anzahl).
        """
        sample_dists = []
        d = 0.0
        while d < actual_len - 1e-6:
            sample_dists.append(d)
            d += sample_interval
        if not sample_dists or (actual_len - sample_dists[-1]) > 1e-3:
            sample_dists.append(actual_len)

        widths = []
        lefts = []
        rights = []
        min_sides = []

        for local_d in sample_dists:
            global_dist = min(seg_start_dist + local_d, total_len)
            pt_geom = part_geom.interpolate(global_dist)
            if pt_geom is None or pt_geom.isEmpty():
                continue

            pt = pt_geom.asPoint()
            if crs_transform is not None:
                pt = crs_transform.transform(pt)

            if width_method == 0:
                normal = self._compute_unit_normal(
                    part_geom, total_len, global_dist, tangent_window, crs_transform
                )
                if normal is None:
                    continue
                nx, ny = normal
                d_left = self._raycast_distance(
                    pt.x(), pt.y(), nx, ny, step_dists, corridor_mask, gt, rows, cols
                )
                d_right = self._raycast_distance(
                    pt.x(), pt.y(), -nx, -ny, step_dists, corridor_mask, gt, rows, cols
                )
                widths.append(d_left + d_right)
                lefts.append(d_left)
                rights.append(d_right)
                min_sides.append(min(d_left, d_right))
            else:
                col = int(math.floor((pt.x() - gt[0]) / gt[1]))
                row = int(math.floor((pt.y() - gt[3]) / gt[5]))
                if 0 <= row < rows and 0 <= col < cols:
                    d_edt = float(dist_arr[row, col])
                else:
                    d_edt = 0.0

                total_w = d_edt * 2.0 if width_method == 1 else d_edt
                widths.append(total_w)
                lefts.append(d_edt)
                rights.append(d_edt)
                min_sides.append(d_edt)

        if not widths:
            return 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0

        mean_w = round(float(np.mean(widths)), 2)
        mean_l = round(float(np.mean(lefts)), 2)
        mean_r = round(float(np.mean(rights)), 2)
        min_side = round(float(np.min(min_sides)), 2)
        min_w = round(float(np.min(widths)), 2)
        max_w = round(float(np.max(widths)), 2)
        return mean_w, mean_l, mean_r, min_side, min_w, max_w, len(widths)

    def _build_segmented_corridor_polygons(
        self,
        lcp_segments,
        corridor_mask,
        gt,
        proj_wkt,
        pixel_height,
        pixel_width,
        lcp_crs,
        nlcc_crs,
        crs_transform,
        poly_fields,
        poly_sink,
        context,
        feedback,
    ):
        """
        Rasterisiert die LCP-Segmente mit ihrer Segment_ID, weist jedem Korridor-Pixel
        per euklidischer Distanztransformation (Voronoi / Normalen-Grenze) die nächste
        Segment_ID zu und polygonisiert das Ergebnis einmalig über GDAL.
        """
        rows, cols = corridor_mask.shape
        srs = osr.SpatialReference()
        if proj_wkt:
            srs.ImportFromWkt(proj_wkt)

        ogr_drv = ogr.GetDriverByName("Memory")
        lcp_ogr_ds = ogr_drv.CreateDataSource("lcp_seg_mem")
        lcp_ogr_layer = lcp_ogr_ds.CreateLayer("lcp_segs", srs=srs, geom_type=ogr.wkbLineString)
        lcp_ogr_layer.CreateField(ogr.FieldDefn("seg_id", ogr.OFTInteger))

        seg_stats_map = {}
        for item in lcp_segments:
            s_id, s_geom = item[0], item[1]
            seg_stats_map[s_id] = item[2:]
            g = QgsGeometry(s_geom)
            if crs_transform is not None:
                g.transform(crs_transform)
            ogr_geom = ogr.CreateGeometryFromWkt(g.asWkt())
            if ogr_geom is not None:
                feat = ogr.Feature(lcp_ogr_layer.GetLayerDefn())
                feat.SetField("seg_id", int(s_id))
                feat.SetGeometry(ogr_geom)
                lcp_ogr_layer.CreateFeature(feat)

        feedback.pushInfo("Rasterisiere LCP-Segmente und teile Korridor im Rasterraum...")
        mem_drv = gdal.GetDriverByName("MEM")
        seg_ds = mem_drv.Create("", cols, rows, 1, gdal.GDT_Int32)
        seg_ds.SetGeoTransform(gt)
        seg_ds.SetProjection(proj_wkt)
        seg_band = seg_ds.GetRasterBand(1)
        seg_band.Fill(0)

        gdal.RasterizeLayer(
            seg_ds,
            [1],
            lcp_ogr_layer,
            options=["ATTRIBUTE=seg_id", "ALL_TOUCHED=TRUE"],
        )
        lcp_id_arr = seg_band.ReadAsArray()
        lcp_ogr_ds = None

        if not np.any(lcp_id_arr > 0):
            seg_ds = None
            return 0

        nearest_y, nearest_x = distance_transform_edt(
            lcp_id_arr == 0,
            sampling=(pixel_height, pixel_width),
            return_distances=False,
            return_indices=True,
        )
        corridor_seg_arr = np.where(
            corridor_mask, lcp_id_arr[nearest_y, nearest_x], 0
        ).astype(np.int32)
        seg_band.WriteArray(corridor_seg_arr)

        mask_ds = mem_drv.Create("", cols, rows, 1, gdal.GDT_Byte)
        mask_ds.SetGeoTransform(gt)
        mask_ds.SetProjection(proj_wkt)
        mask_band = mask_ds.GetRasterBand(1)
        mask_band.WriteArray((corridor_seg_arr > 0).astype(np.uint8))

        feedback.pushInfo("Polygonisiere segmentierten Korridor...")
        poly_ogr_ds = ogr_drv.CreateDataSource("poly_seg_mem")
        poly_ogr_layer = poly_ogr_ds.CreateLayer("corridor_polys", srs=srs, geom_type=ogr.wkbPolygon)
        poly_ogr_layer.CreateField(ogr.FieldDefn("seg_id", ogr.OFTInteger))

        gdal.Polygonize(seg_band, mask_band, poly_ogr_layer, 0, [], callback=None)

        back_transform = None
        if nlcc_crs != lcp_crs:
            back_transform = QgsCoordinateTransform(nlcc_crs, lcp_crs, context.transformContext())

        poly_count = poly_ogr_layer.GetFeatureCount()
        written = 0
        for idx, ogr_feat in enumerate(poly_ogr_layer):
            if feedback.isCanceled():
                break

            s_id = int(ogr_feat.GetField("seg_id"))
            if s_id not in seg_stats_map:
                continue

            q_geom = QgsGeometry.fromWkt(ogr_feat.GetGeometryRef().ExportToWkt())
            if q_geom is None or q_geom.isEmpty():
                continue

            if back_transform is not None:
                q_geom.transform(back_transform)

            (
                s_count,
                s_width,
                s_nlcc,
                s_left,
                s_right,
                s_min_side,
                s_min,
                s_max,
                s_settlement,
                s_label,
            ) = seg_stats_map[s_id]

            out_feat = QgsFeature(poly_fields)
            out_feat.setGeometry(q_geom)
            out_feat.setAttributes([
                s_id,
                s_count,
                s_width,
                s_nlcc,
                s_left,
                s_right,
                s_min_side,
                s_min,
                s_max,
                s_settlement,
                s_label,
            ])
            poly_sink.addFeature(out_feat, QgsFeatureSink.FastInsert)
            written += 1

            if poly_count > 0 and idx % 100 == 0:
                feedback.setProgress(60 + int((idx + 1) / poly_count * 40))

        seg_ds = None
        mask_ds = None
        poly_ogr_ds = None
        return written

    def processAlgorithm(self, parameters, context, feedback):
        lcp_source = self.parameterAsSource(parameters, self.INPUT_LCP, context)
        nlcc_layer = self.parameterAsRasterLayer(parameters, self.INPUT_NLCC, context)
        settlement_source = self.parameterAsSource(parameters, self.INPUT_SETTLEMENT, context)
        width_method = self.parameterAsEnum(parameters, self.WIDTH_METHOD, context)
        seg_length = self.parameterAsDouble(parameters, self.SEGMENT_LENGTH, context)
        sample_interval = self.parameterAsDouble(parameters, self.SAMPLE_INTERVAL, context)
        tangent_window = self.parameterAsDouble(parameters, self.TANGENT_WINDOW, context)
        max_side_dist = self.parameterAsDouble(parameters, self.MAX_SIDE_DIST, context)
        cwd_cutoff = self.parameterAsDouble(parameters, self.CWD_CUTOFF, context)
        create_polygons = self.parameterAsBoolean(parameters, self.CREATE_POLYGONS, context)

        self.c1_max = self.parameterAsDouble(parameters, self.CLASS_1_MAX, context)
        self.c2_max = self.parameterAsDouble(parameters, self.CLASS_2_MAX, context)
        self.c3_max = self.parameterAsDouble(parameters, self.CLASS_3_MAX, context)
        self.dest_id = None
        self.dest_poly_id = None

        if sample_interval <= 0:
            raise QgsProcessingException(
                self.tr("Das Messintervall muss größer als 0 Meter sein.")
            )

        if not (self.c1_max <= self.c2_max <= self.c3_max):
            raise QgsProcessingException(
                self.tr("Die Klassengrenzen müssen aufsteigend sein (Klasse 1 <= Klasse 2 <= Klasse 3).")
            )

        if lcp_source is None or nlcc_layer is None or settlement_source is None:
            raise QgsProcessingException(self.tr("Ungültige oder fehlende Eingabelayer."))

        if nlcc_layer.crs().isGeographic():
            feedback.pushWarning(
                "Hinweis: Das NLCC-Raster liegt in einem geografischen CRS (Grad) vor. "
                "Für exakte Meterwerte wird ein projiziertes CRS (z. B. EPSG:31254 / 31287) empfohlen."
            )

        # 1. NLCC-Raster laden und Korridor-Maske erzeugen
        feedback.pushInfo("Lade NLCC-Raster und erstelle Korridor-Maske...")
        ds = gdal.Open(nlcc_layer.source())
        if ds is None:
            raise QgsProcessingException(self.tr("NLCC-Raster konnte nicht mit GDAL geöffnet werden."))

        band = ds.GetRasterBand(1)
        nodata = band.GetNoDataValue()
        nlcc_arr = band.ReadAsArray().astype(np.float64)
        gt = ds.GetGeoTransform()
        proj_wkt = ds.GetProjection()
        rows, cols = nlcc_arr.shape
        pixel_width = abs(gt[1])
        pixel_height = abs(gt[5])
        ds = None

        if abs(gt[2]) > 1e-9 or abs(gt[4]) > 1e-9:
            feedback.pushWarning(
                "Hinweis: Das NLCC-Raster besitzt eine Rotation. Die Pixelzuordnung setzt ein "
                "nordorientiertes Raster voraus."
            )

        valid_mask = ~np.isnan(nlcc_arr)
        if nodata is not None and not math.isnan(nodata):
            valid_mask &= nlcc_arr != nodata

        corridor_mask = valid_mask & (nlcc_arr <= cwd_cutoff)

        # Distanztransformation nur berechnen, wenn Methode 1 oder 2 gewählt wurde
        dist_arr = None
        if width_method in (1, 2):
            dist_arr = distance_transform_edt(
                corridor_mask, sampling=(pixel_height, pixel_width)
            )

        # Schrittweite für Querschnittsmessung (halbe Pixelgröße, begrenzt auf 0,5 bis 5,0 m)
        ray_step = min(max(min(pixel_width, pixel_height) * 0.5, 0.5), 5.0)
        step_dists = np.arange(0.0, max_side_dist + ray_step, ray_step)

        lcp_crs = lcp_source.sourceCrs()
        nlcc_crs = nlcc_layer.crs()
        crs_transform = None
        if lcp_crs != nlcc_crs:
            crs_transform = QgsCoordinateTransform(lcp_crs, nlcc_crs, context.transformContext())

        # 2. Räumlichen Index für Siedlungsumhüllende erstellen
        feedback.pushInfo("Lade Siedlungsumhüllende und erstelle räumlichen Index...")
        settlement_index, settlement_items = self._build_settlement_index(
            settlement_source=settlement_source,
            lcp_source=lcp_source,
            lcp_crs=lcp_crs,
            context=context,
            feedback=feedback,
        )

        # 3. Ausgabefelder und Sinks vorbereiten
        out_fields = QgsFields(lcp_source.fields())
        out_fields.append(QgsField("Segment_ID", QVariant.Int))
        out_fields.append(QgsField("Segment_m", QVariant.Double))
        out_fields.append(QgsField("Messpunkte", QVariant.Int))
        out_fields.append(QgsField("Korridorbreite", QVariant.Double))
        out_fields.append(QgsField("Breite_NLCC", QVariant.Double))
        out_fields.append(QgsField("Breite_Links", QVariant.Double))
        out_fields.append(QgsField("Breite_Rechts", QVariant.Double))
        out_fields.append(QgsField("Breite_Min_Seite", QVariant.Double))
        out_fields.append(QgsField("Breite_Min", QVariant.Double))
        out_fields.append(QgsField("Breite_Max", QVariant.Double))
        out_fields.append(QgsField("Siedlung", QVariant.Int))
        out_fields.append(QgsField("Bewertung", QVariant.String, len=60))

        (sink, dest_id) = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            out_fields,
            QgsWkbTypes.LineString,
            lcp_crs,
        )
        self.dest_id = dest_id

        poly_fields = QgsFields()
        poly_fields.append(QgsField("Segment_ID", QVariant.Int))
        poly_fields.append(QgsField("Messpunkte", QVariant.Int))
        poly_fields.append(QgsField("Korridorbreite", QVariant.Double))
        poly_fields.append(QgsField("Breite_NLCC", QVariant.Double))
        poly_fields.append(QgsField("Breite_Links", QVariant.Double))
        poly_fields.append(QgsField("Breite_Rechts", QVariant.Double))
        poly_fields.append(QgsField("Breite_Min_Seite", QVariant.Double))
        poly_fields.append(QgsField("Breite_Min", QVariant.Double))
        poly_fields.append(QgsField("Breite_Max", QVariant.Double))
        poly_fields.append(QgsField("Siedlung", QVariant.Int))
        poly_fields.append(QgsField("Bewertung", QVariant.String, len=60))

        poly_sink = None
        if create_polygons:
            (poly_sink, dest_poly_id) = self.parameterAsSink(
                parameters,
                self.OUTPUT_POLYGONS,
                context,
                poly_fields,
                QgsWkbTypes.Polygon,
                lcp_crs,
            )
            self.dest_poly_id = dest_poly_id

        # 4. LCP segmentieren, Korridorbreite berechnen und Siedlungsschnitt prüfen
        method_names = [
            "Gesamtbreite senkrecht (Links + Rechts)",
            "2 × kürzester Kantenabstand",
            "einseitiger Mindestabstand",
        ]
        feedback.pushInfo(
            f"Segmentiere LCP ({seg_length:.1f} m), Methode '{method_names[width_method]}', "
            f"Messintervall {sample_interval:.1f} m..."
        )
        total = lcp_source.featureCount()
        seg_id = 1
        settlement_hit_count = 0
        lcp_segments = []
        lcp_progress_weight = 50 if create_polygons else 100

        for idx, feat in enumerate(lcp_source.getFeatures()):
            if feedback.isCanceled():
                break

            geom = feat.geometry()
            if geom is None or geom.isEmpty():
                continue

            for part in geom.constParts():
                if feedback.isCanceled():
                    break

                total_len = part.length()
                if total_len <= 1e-6:
                    continue

                part_geom = QgsGeometry(part.clone())
                dist_along = 0.0
                while dist_along < total_len - 1e-6:
                    end_dist = min(dist_along + seg_length, total_len)
                    sub_curve = part.curveSubstring(dist_along, end_dist)

                    if sub_curve is not None:
                        seg_geom = QgsGeometry(sub_curve)
                        actual_len = seg_geom.length()

                        if not seg_geom.isEmpty() and actual_len > 1e-6:
                            (
                                mean_nlcc_w,
                                mean_left,
                                mean_right,
                                min_side,
                                min_w,
                                max_w,
                                sample_count,
                            ) = self._sample_corridor_width(
                                part_geom=part_geom,
                                total_len=total_len,
                                seg_start_dist=dist_along,
                                actual_len=actual_len,
                                sample_interval=sample_interval,
                                tangent_window=tangent_window,
                                step_dists=step_dists,
                                width_method=width_method,
                                corridor_mask=corridor_mask,
                                dist_arr=dist_arr,
                                gt=gt,
                                rows=rows,
                                cols=cols,
                                crs_transform=crs_transform,
                            )

                            hits_settlement = self._intersects_settlement(
                                seg_geom=seg_geom,
                                settlement_index=settlement_index,
                                settlement_items=settlement_items,
                            )

                            if hits_settlement:
                                corridor_width = 0.0
                                settlement_flag = 1
                                settlement_hit_count += 1
                            else:
                                corridor_width = mean_nlcc_w
                                settlement_flag = 0

                            class_label = self._classify_width(corridor_width, hits_settlement)

                            new_feat = QgsFeature(out_fields)
                            new_feat.setGeometry(seg_geom)
                            attrs = feat.attributes()
                            attrs.extend([
                                seg_id,
                                round(actual_len, 2),
                                sample_count,
                                corridor_width,
                                mean_nlcc_w,
                                mean_left,
                                mean_right,
                                min_side,
                                min_w,
                                max_w,
                                settlement_flag,
                                class_label,
                            ])
                            new_feat.setAttributes(attrs)
                            sink.addFeature(new_feat, QgsFeatureSink.FastInsert)

                            if create_polygons:
                                lcp_segments.append((
                                    seg_id,
                                    seg_geom,
                                    sample_count,
                                    corridor_width,
                                    mean_nlcc_w,
                                    mean_left,
                                    mean_right,
                                    min_side,
                                    min_w,
                                    max_w,
                                    settlement_flag,
                                    class_label,
                                ))
                            seg_id += 1

                    dist_along = end_dist

            if total > 0:
                feedback.setProgress(int((idx + 1) / total * lcp_progress_weight))

        settlement_items.clear()
        results = {self.OUTPUT: dest_id}

        # 5. Optional: Hochperformante Korridor-Polygone erzeugen
        if create_polygons and poly_sink is not None:
            feedback.setProgress(55)
            written_polys = self._build_segmented_corridor_polygons(
                lcp_segments=lcp_segments,
                corridor_mask=corridor_mask,
                gt=gt,
                proj_wkt=proj_wkt,
                pixel_height=pixel_height,
                pixel_width=pixel_width,
                lcp_crs=lcp_crs,
                nlcc_crs=nlcc_crs,
                crs_transform=crs_transform,
                poly_fields=poly_fields,
                poly_sink=poly_sink,
                context=context,
                feedback=feedback,
            )
            feedback.setProgress(100)
            feedback.pushInfo(
                f"Fertig: {seg_id - 1} LCP-Segmente ({settlement_hit_count} wegen Siedlungsschnitt "
                f"als undurchlässig eingestuft) und {written_polys} Korridor-Polygone erzeugt."
            )
            results[self.OUTPUT_POLYGONS] = self.dest_poly_id
        else:
            feedback.pushInfo(
                f"Fertig: {seg_id - 1} LCP-Segmente erzeugt ({settlement_hit_count} wegen "
                f"Siedlungsschnitt als undurchlässig eingestuft; ohne Korridor-Polygone)."
            )

        return results

    def _create_color_ramp_and_classes(self):
        """Erzeugt den gemeinsamen Rot-Grün-Farbverlauf und die 4 Klassendefinitionen."""
        ramp = QgsGradientColorRamp(
            QColor(215, 25, 28),   # Rot (Undurchlässig)
            QColor(26, 150, 65),   # Grün (Ungestört)
            False,
            [
                QgsGradientStop(0.33, QColor(253, 174, 97)),   # Orange
                QgsGradientStop(0.66, QColor(166, 217, 106)),  # Gelbgrün
            ],
        )

        class_defs = [
            (0.0, self.c1_max, self.CLASS_LABEL_1, 0.0),
            (self.c1_max, self.c2_max, self.CLASS_LABEL_2, 0.33),
            (self.c2_max, self.c3_max, self.CLASS_LABEL_3, 0.66),
            (self.c3_max, 999999999.0, self.CLASS_LABEL_4, 1.0),
        ]
        return ramp, class_defs

    def postProcessAlgorithm(self, context, feedback):
        """Wendet denselben 4-Klassen-Style auf LCP-Segmente und (falls erzeugt) Korridor-Polygone an."""
        ramp, class_defs = self._create_color_ramp_and_classes()

        # 1. Style für LCP-Linienlayer
        if self.dest_id:
            line_layer = QgsProcessingUtils.mapLayerFromString(self.dest_id, context)
            if line_layer is not None:
                line_ranges = []
                for lower, upper, label, ramp_pos in class_defs:
                    symbol = QgsLineSymbol.createSimple(
                        {"width": "1.4", "capstyle": "flat", "joinstyle": "round"}
                    )
                    symbol.setColor(ramp.color(ramp_pos))
                    line_ranges.append(QgsRendererRange(lower, upper, symbol, label))

                line_renderer = QgsGraduatedSymbolRenderer("Korridorbreite", line_ranges)
                line_renderer.setSourceColorRamp(ramp.clone())
                line_layer.setRenderer(line_renderer)
                line_layer.triggerRepaint()

        # 2. Style für NLCC-Korridorpolygone (nur wenn erzeugt)
        if self.dest_poly_id:
            poly_layer = QgsProcessingUtils.mapLayerFromString(self.dest_poly_id, context)
            if poly_layer is not None:
                poly_ranges = []
                for lower, upper, label, ramp_pos in class_defs:
                    symbol = QgsFillSymbol.createSimple(
                        {"outline_style": "no"}
                    )
                    symbol.setColor(ramp.color(ramp_pos))
                    poly_ranges.append(QgsRendererRange(lower, upper, symbol, label))

                poly_renderer = QgsGraduatedSymbolRenderer("Korridorbreite", poly_ranges)
                poly_renderer.setSourceColorRamp(ramp.clone())
                poly_layer.setRenderer(poly_renderer)
                poly_layer.setOpacity(0.6)
                poly_layer.triggerRepaint()

        return {}