from routes.chunks import _compact_placement_semantics


def test_cad_projection_keeps_only_identity_and_invalid_markers():
    ref = dict(schema="vp-cad-projection/1", scope="manual_4", key="binder", revision=3,
               sourceId="design_manual_4_k_binder")

    def compact(projection, source="vectoplan-cad"):
        command = dict(metadata=dict(source=source, cadProjection=projection))
        return _compact_placement_semantics({}, command)["model"].get("cadProjection")

    assert compact(dict(ref, mesh_mm=[1, 2, 3], recipe=dict(secret=True))) == ref
    assert compact(ref, "vectoplan-editor") == ref
    assert compact(ref, "native") is None
    for invalid in (None, {}, dict(ref, schema="v2"), dict(ref, revision=True),
                    dict(ref, key=""), dict(ref, sourceId="a" * 181)):
        assert compact(invalid) == {"invalid": True}
