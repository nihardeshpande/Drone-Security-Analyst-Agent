from app.perception import (
    Detection,
    PerceptionResult,
    TextDetector,
    bbox_to_text,
    parse_vlm_response,
    validate_detection,
)


def test_text_detector_vehicle_with_color():
    result = TextDetector().detect("Blue Ford F150 spotted at garage, 12:00.")
    assert result.caption == "Blue Ford F150 spotted at garage, 12:00."
    assert len(result.detections) == 1
    detection = result.detections[0]
    assert detection.kind == "vehicle"
    assert detection.label in ("truck", "f150")
    assert detection.color == "blue"
    assert detection.conf == 1.0


def test_text_detector_person_without_color():
    result = TextDetector().detect("person loitering at gate")
    assert result.caption == "person loitering at gate"
    assert result.detections == (
        Detection(kind="person", label="person", color=None, bbox=None, conf=1.0),
    )


def test_text_detector_black_car():
    result = TextDetector().detect("Black car exiting basement")
    assert result.detections[0].kind == "vehicle"
    assert result.detections[0].label == "car"
    assert result.detections[0].color == "black"


def test_text_detector_gibberish():
    result = TextDetector().detect("nothing notable happened")
    assert result.caption == "nothing notable happened"
    assert result.detections == ()


def test_parse_vlm_response():
    text = (
        '{"caption": "A white sedan drives past parked grey cars.", '
        '"detections": ['
        '{"kind": "Vehicle", "label": "SEDAN", "color": "White", '
        '"bbox": [0.1, 0.2, 0.3, 0.4], "conf": 0.9},'
        '{"kind": "truck", "label": "lorry", "color": null, "bbox": null, "conf": 0.5}'
        "]}"
    )
    result = parse_vlm_response(text)
    assert result.caption == "A white sedan drives past parked grey cars."
    assert result.detections == (
        Detection(
            kind="vehicle", label="sedan", color="white",
            bbox=(0.1, 0.2, 0.3, 0.4), conf=0.9,
        ),
    )


def test_parse_vlm_response_clamps_values():
    result = parse_vlm_response(
        '{"caption": "Two cars at the gate.", '
        '"detections": [{"kind": "vehicle", "label": "car", "color": null, '
        '"bbox": [1.2, 0.2, 0.5, 0.25], "conf": 1.7}]}'
    )
    detection = result.detections[0]
    assert detection.conf == 1.0
    assert detection.bbox == (1.0, 0.2, 0.5, 0.25)


def test_bbox_scaled_xywh():
    detection = validate_detection(
        {"kind": "vehicle", "label": "car", "bbox": [100, 200, 300, 400], "conf": 0.9}
    )
    assert detection.bbox == (0.1, 0.2, 0.3, 0.4)


def test_bbox_normalized_xyxy_variant():
    import pytest

    detection = validate_detection(
        {"kind": "person", "label": "person", "bbox": [0.89, 0.05, 0.96, 0.17], "conf": 0.9}
    )
    assert detection.bbox == pytest.approx((0.89, 0.05, 0.07, 0.12))


def test_bbox_native_yx_convention():
    detection = validate_detection(
        {"kind": "vehicle", "label": "car", "bbox": [103, 545, 287, 999], "conf": 0.9}
    )
    assert detection.bbox == (0.545, 0.103, 0.454, 0.184)


def test_bbox_degenerate_dropped():
    assert validate_detection(
        {"kind": "vehicle", "label": "car", "bbox": [0.5, 0.5, 0, 0.1], "conf": 0.9}
    ).bbox is None


def test_parse_vlm_response_missing_caption():
    try:
        parse_vlm_response('{"detections": []}')
    except ValueError as exc:
        assert "caption" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_parse_vlm_response_empty_detections():
    result = parse_vlm_response('{"caption": "Empty street.", "detections": []}')
    assert result == PerceptionResult(caption="Empty street.", detections=())


def test_validate_detection_rejects_bad_kind():
    assert validate_detection({"kind": "drone", "label": "quadcopter"}) is None
    assert validate_detection("not a dict") is None


def test_string_null_color_becomes_none():
    detection = validate_detection(
        {"kind": "person", "label": "person", "color": "null", "conf": 0.5}
    )
    assert detection.color is None


def test_bbox_to_text():
    assert bbox_to_text((0.1, 0.2, 0.3, 0.4)) == "0.100,0.200,0.300,0.400"
    assert bbox_to_text(None) is None
