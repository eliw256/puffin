# Puffin's own KiCad symbols

`Puffin.kicad_sym` holds symbols that KiCad 9's stock libraries lack. Puffin resolves the library
name `Puffin` here after the project's `sym-lib-table`, the global table and the stock folder, and
embeds the symbol into the schematic like any other. KiCad then draws it from the schematic's own
copy; to edit it in KiCad, add this file to the project's symbol library table as `Puffin`.

- `Puffin:TVS_Unidirectional_IO_GND`: a one-channel unidirectional TVS/ESD diode, pin 1 IO
  (cathode), pin 2 GND (anode). Drawn like `Device:D` (cathode on the left) with bent cathode-bar
  ends. Made 2026-11-27 for the TI ESD441, because KiCad 9.0.0 has no ESD441 symbol and no
  generic unidirectional TVS symbol (`Device:D_TVS` is bidirectional).
