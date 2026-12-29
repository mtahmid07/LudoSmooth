# Working on this project

## Branches
`main` is always deployable. Do each change on its own branch:

    git switch main
    git pull
    git switch -c feature/sound-effects
    # edit and test
    git add .
    git commit -m "feat: add dice sound"
    git push -u origin feature/sound-effects

Open a pull request on GitHub, wait for CI to pass, then merge.

## Commit messages
Start with `feat:`, `fix:`, `docs:`, `test:`, `refactor:` or `chore:`.

## Versions (MAJOR.MINOR.PATCH)
- PATCH (1.0.1): bug fixes
- MINOR (1.1.0): new features
- MAJOR (2.0.0): changes that break how existing play or clients work

## Release checklist
1. Set `__version__` in `app/__init__.py` and the `?v=` numbers in `static/index.html`.
2. Move the entries under *Unreleased* in `CHANGELOG.md` to a new version heading with the date.
3. Merge to `main` and wait for CI to pass.
4. Tag it: `git tag -a v1.1.0 -m "v1.1.0"` then `git push origin v1.1.0`.
5. On GitHub, create a Release from the tag and paste the changelog entry.
6. Check the live site (see `docs/DEPLOYMENT.md`).

## Definition of done
Code, tests, relevant documents and a changelog line, all in the same pull request.
Deploy when nobody is playing: a deploy ends running games.
