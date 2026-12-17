from aniworld.models.common.naming import template_path


def test_missing_year_leaves_no_space_before_the_extension(tmp_path):
    path = template_path(
        tmp_path,
        "{title} ({year}) [imdbid-{imdbid}]/Season {season}/{title} S{season}E{episode}.mkv",
        {
            "title": "Sonne und Beton",
            "year": "",
            "imdbid": "",
            "season": "",
            "episode": "",
        },
        is_series=False,
        movie_folder=True,
    )
    assert path.name == "Sonne und Beton.mkv"
    assert path.parent.name == "Sonne und Beton"


def test_year_present_keeps_the_usual_name(tmp_path):
    path = template_path(
        tmp_path,
        "{title} ({year}) [imdbid-{imdbid}]/Season {season}/{title} S{season}E{episode}.mkv",
        {
            "title": "Sonne und Beton",
            "year": "2023",
            "imdbid": "",
            "season": "",
            "episode": "",
        },
        is_series=False,
        movie_folder=True,
    )
    assert path.name == "Sonne und Beton (2023).mkv"
