"""Układ pionowej rolki: film w środku na rozmytym tle, szablon na wierzchu."""
from dataclasses import dataclass

WIDTH, HEIGHT = 2160, 3840
LOWEST_CAPTION = 2880


@dataclass(frozen=True)
class Layout:
    scaled: tuple   # rozmiar całego filmu po powiększeniu
    visible: tuple  # ile z tego widać w rolce

    @property
    def source_crop(self):
        """Wycinek oryginalnego filmu, który zobaczy widz (składnia filtra crop)."""
        return f"iw*{self.visible[0] / self.scaled[0]:.5f}:ih*{self.visible[1] / self.scaled[1]:.5f}"

    @property
    def captions_top(self):
        """Napisy są tuż pod filmem, ale nie niżej niż przyciski i opis na TikToku."""
        return min((HEIGHT + self.visible[1]) // 2 + 50, LOWEST_CAPTION)

    @property
    def reel_crop(self):
        """To samo miejsce na gotowej rolce."""
        return f"{self.visible[0]}:{self.visible[1]}"


def layout_for(width, height):
    """Zwykły film jest powiększony o połowę i przycięty z boków. Pionowy i kwadratowy mieści się cały."""
    scaled_w = WIDTH * 3 // 2 if width / height >= 1.25 else min(WIDTH, HEIGHT * width / height)
    scaled = (round(scaled_w / 2) * 2, round(scaled_w * height / width / 2) * 2)
    return Layout(scaled, (min(WIDTH, scaled[0]), min(HEIGHT, scaled[1])))
