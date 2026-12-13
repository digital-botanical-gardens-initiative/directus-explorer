# Sample photo gallery

## Open it

From any network, open <https://nextcloud-pix.earthmetabolome.org/> and sign in with your personal gallery login. Search for a full or partial sample code, select a result and scroll to its Directus field metadata. Select **Open full size** beneath a preview to inspect the stored Nextcloud image in a new tab.

Holders of a Commons server account can also use an SSH tunnel. Run this command on the laptop over the network or VPN normally used for SSH, leave the terminal open, and open <http://127.0.0.1:8765/>.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8765:/run/user/1001/sample-photo-gallery/http.sock allardpm@134.21.20.118
```

## Data and access

The gallery is a read-only snapshot, rebuilt nightly at 03:00 Europe/Zurich. It joins `Field_Data` records from Directus with JPEGs in the EMI Nextcloud `output/pictures` and `output/pictures_raw` folders. QField's `picture_map.json` supplies the names of renamed files. The catalog preserves missing references and distinguishes photos without a matching field record. Full-size links serve the archived file bytes. The service makes smaller previews on demand. The page shows the snapshot date in UTC.

Field records may include collector names and precise coordinates. Keep access limited to people permitted to see these data and images.

The gallery NGINX on the Commons server listens on a Unix socket in the service account's private runtime directory and on `134.21.20.118:8766`. The network port accepts only the front VM `134.21.85.84`. That VM serves `nextcloud-pix.earthmetabolome.org` over HTTPS, requires a per-person login for every path, and forwards authenticated requests to port `8766`. The gallery process reads only the exported snapshot. It has no Directus credentials or Nextcloud access.

## Install or update on the Commons server

Run from the root of a checkout of this repository whose `.env` grants read access to `Field_Data`. The refresh uses that `.env` through a link, the QField map at `/media/data/qfieldcloud_data/data/picture_map.json`, and Docker access to read the photo folders as `www-data` in the `nextcloud_app` container. Each refresh hard-links unchanged pictures from the published snapshot, so it uses extra space only for new or changed pictures.

Everything the gallery uses lives in `/media/data/sample-photo-gallery`, next to the Nextcloud data it copies, because a snapshot holds a full copy of the selected JPEGs. The folder is readable only by the service account. The units and `refresh.py` name this path, so a different location means changing all three.

```sh
set -e
base=/media/data/sample-photo-gallery
install -d -m 700 "$base" "$base/snapshots" "$HOME/.config/systemd/user"
rm -rf "$base/app" && install -d -m 700 "$base/app"
git archive HEAD pyproject.toml uv.lock README.md LICENSE src scripts/sample_gallery | tar -x -C "$base/app"
uv sync --frozen --no-dev --project "$base/app"
ln -sfn "$PWD/.env" "$base/directus.env"
install -m 600 scripts/sample_gallery/nginx.conf "$base/nginx.conf"
install -m 600 scripts/sample_gallery/sample-photo-gallery.service \
  scripts/sample_gallery/sample-photo-gallery-refresh.service \
  scripts/sample_gallery/sample-photo-gallery-refresh.timer "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable sample-photo-gallery.service sample-photo-gallery-refresh.timer
systemctl --user restart sample-photo-gallery.service
systemctl --user start sample-photo-gallery-refresh.timer
```

On a new host, run `systemctl --user start sample-photo-gallery-refresh.service` once to build the first snapshot. The service account needs `loginctl enable-linger` so its services run without a login session.

## Refresh

The timer runs `scripts/sample_gallery/refresh.py`. It exports a new timestamped snapshot, rejects it if its sample entries or photo links fell by more than 5 percent, switches the `site` link, checks that the gallery serves the new catalog, then deletes the superseded snapshot. A failed step leaves the previous snapshot serving. To refresh immediately, run `systemctl --user start sample-photo-gallery-refresh.service`. To read the result of the last run, use `journalctl --user -u sample-photo-gallery-refresh.service`.

To diagnose the gallery itself, run `systemctl --user status sample-photo-gallery.service` and `curl --unix-socket "$XDG_RUNTIME_DIR/sample-photo-gallery/http.sock" -I http://localhost/`.
