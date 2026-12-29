from shortmanager.layout import layout_for


def test_ordinary_film_is_enlarged_and_cropped():
    look = layout_for(1920, 1080)
    assert look.scaled == (3240, 1822) and look.visible == (2160, 1822)
    assert look.source_crop.startswith("iw*0.66667:ih*1.0")


def test_vertical_film_fits_whole():
    look = layout_for(1080, 1920)
    assert look.scaled == look.visible == (2160, 3840)


def test_everything_is_even_and_inside_the_frame():
    for size in ((1920, 800), (1440, 1080), (1000, 1000), (853, 480), (607, 1080)):
        look = layout_for(*size)
        assert all(n % 2 == 0 for n in (*look.scaled, *look.visible))
        assert look.visible[0] <= 2160 and look.visible[1] <= 3840
