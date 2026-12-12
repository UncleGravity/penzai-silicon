# SPDX-License-Identifier: Apache-2.0
# Tiny density layouts: clean, missing Metal1, and a known wide COMP gap.
raise "output directory is required" unless $output

[
  ["density-clean", false, false],
  ["density-missing-metal1", true, false],
  ["density-wide-comp-gap", false, true]
].each do |name, omit_metal1, wide_comp_gap|
  layout = RBA::Layout.new
  layout.dbu = 0.001
  cell = layout.create_cell("DENSITY")
  # Border establishes a 100um square die. All checked layers cover 50%.
  cell.shapes(layout.layer(63, 0)).insert(RBA::Box.new(0, 0, 100_000, 100_000))
  [22, 30, 34, 36, 42, 46, 81, 53].each do |number|
    next if omit_metal1 && number == 34
    shapes = cell.shapes(layout.layer(number, 0))
    if number == 22 && !wide_comp_gap
      # DCF.1a also forbids unfilled COMP gaps >=20um. Keep 50% coverage
      # using 10um stripes/gaps instead of leaving half the die empty.
      0.step(80_000, 20_000) do |x|
        shapes.insert(RBA::Box.new(x, 0, x + 10_000, 100_000))
      end
    else
      shapes.insert(RBA::Box.new(0, 0, 50_000, 100_000))
    end
  end
  layout.write(File.join($output, "#{name}.gds"))
end
puts "DENSITY_FIXTURES_CREATED"
