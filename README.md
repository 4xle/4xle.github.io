# 4xle.github.io

Source for [4xle.github.io](https://4xle.github.io), a portfolio built with the
native GitHub Pages Jekyll build (no remote theme, only Pages-supported plugins).

## Layout

| Path | What it is |
| --- | --- |
| `professional/<slug>/index.md` | Project page (`layout: project`) |
| `professional/<slug>/deep-dive.md` | Long-form write-up (`layout: deep-dive`) |
| `professional/<slug>/example/` | Self-contained example package with tests. Browsed on GitHub; not part of the built site |
| `assets/animations/<slug>/` | HTML animation sources (video frames) and the graph explorer |
| `assets/media/<slug>/` | Rendered clips (`.webm`, `.mp4`) and posters (`.png`) |
| `academic/` | Academic page (in progress) |
| `_layouts/`, `_includes/`, `_sass/`, `assets/css`, `assets/js` | Theme |

Every example is written from scratch against synthetic or public data. Run one with:

```sh
cd professional/<slug>/example
uv run pytest
```

## Preview locally

```sh
docker run --rm -v "$PWD":/srv/site -w /srv/site -p 4000:4000 ruby:3.3 \
  bash -c 'bundle install && bundle exec jekyll serve --host 0.0.0.0'
```

Then open <http://localhost:4000>.
