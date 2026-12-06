# README screenshots

The overview shows the table and rack after both demo photos have been read.
The result shows four played tiles outlined in amber, a joker representing
black 11, and the black 13 left on the rack.

Both images were captured in desktop Chromium 158.0.8127.92 from the static
preview built at `5dbdcb4ea592c1da5dc63bf23fbdc653e75d37f1`. The input
photos were generated from the bundled tile atlas. The local reader identified
all eight tiles. With the player already opened, the Go/Wasm solver found an
optimal four-tile move. An independent `check-move` request validated the
played IDs and final position. These screenshots illustrate the workflow with
generated images.

The depicted tile artwork is adapted from **Multicolor Rummikub tiles** by
[KlaasYK](https://www.printables.com/model/130082-multicolor-rummikub-tiles).
The screenshots are distributed under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
Changes include rendering the original tile meshes in ivory and four colors,
compositing them into demo inputs, and capturing them in the assistant UI.
See [tile-art source and reproduction](../tile-art.md) for the mesh, atlas and
license details. This notice applies to these images, not the separate app code.
