// SPDX-License-Identifier: Apache-2.0
`ifndef CHIP_CONFIG_SVH
`define CHIP_CONFIG_SVH

// Active wafer.space 1x0p5 chip. Physical pad order is defined in
// librelane/slots/slot_1x0p5.yaml. Clock and reset each have a separate pad.

// Power and ground pads.
`ifdef FIVE_FEED_PADS
`define NUM_DVDD_PADS 3
`define NUM_DVSS_PADS 3
`define NUM_VDD_PADS 5
`define NUM_VSS_PADS 5
`elsif THREE_FEED_PADS
`define NUM_DVDD_PADS 5
`define NUM_DVSS_PADS 5
`define NUM_VDD_PADS 3
`define NUM_VSS_PADS 3
`else
`define NUM_DVDD_PADS 7
`define NUM_DVSS_PADS 7
`define NUM_VDD_PADS 1
`define NUM_VSS_PADS 1
`endif

// Signal pads.
`define NUM_INPUT_PADS 4
`define NUM_BIDIR_PADS 46
`define NUM_ANALOG_PADS 4

`endif
