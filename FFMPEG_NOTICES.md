# FFmpeg notice

The application obtains its FFmpeg executable from the `imageio-ffmpeg` Python package at runtime. FFmpeg is a separate upstream project and is distributed under the license terms of the particular FFmpeg build included by that package. Review the upstream package and FFmpeg license notices before redistributing a compiled application outside your own use:

- https://github.com/imageio/imageio-ffmpeg
- https://ffmpeg.org/legal.html

The source archive in this repository does not include a manually copied FFmpeg executable; the Windows packaging workflow bundles the executable supplied by the installed package.
