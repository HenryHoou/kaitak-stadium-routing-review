from m2_service import arrival_replays


def test_catalogue_finds_generated_archived_and_legacy_runs(tmp_path, monkeypatch):
    package = tmp_path / "contributions" / "zhuoshi"
    legacy = package.parent / "zhuoshi-runs" / "assembly-arrivals"
    custom = tmp_path / "external"
    roots = (legacy, package / "recordings", package / "runs" / "assembly-arrivals", custom)
    files = []
    for directory in roots:
        recording = directory / "example" / "arrival-replay.sqlite"
        recording.parent.mkdir(parents=True)
        recording.touch()
        files.append(recording)

    monkeypatch.setattr(arrival_replays, "PACKAGE_ROOT", package)
    monkeypatch.setattr(arrival_replays, "DEFAULT_ROOT", legacy)
    monkeypatch.setattr(arrival_replays, "ROOT", legacy)
    assert set(arrival_replays.catalogue().values()) == set(files[:3])

    monkeypatch.setattr(arrival_replays, "ROOT", custom)
    assert set(arrival_replays.catalogue().values()) == {files[3]}
