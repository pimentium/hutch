# Sounds

The bunny plays `bunny3.mp3` after it connects; `--login-sound` or `HUTCH_LOGIN_SOUND` selects another file.

Use MP3, mono, 44.1 kHz, 64 kbit/s, without tags or cover art, at most 290,000 bytes (about 35 seconds):

```bash
ffmpeg -i input.wav -vn -map_metadata -1 -ac 1 -ar 44100 -b:a 64k -id3v2_version 0 sounds/mysound.mp3
```

The deployment packs the committed files of this folder.
