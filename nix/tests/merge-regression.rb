# SPDX-License-Identifier: Apache-2.0
# Named numeric values must follow their tag names across RDB merges.
# Deliberately create the same names in a different order, including a user/
# system name collision, and preserve unnamed geometry and item tags.
a = RBA::ReportDatabase.new("target")
b = RBA::ReportDatabase.new("source")
[a, b].each do |db|
  db.top_cell_name = "top"
  db.create_cell("top")
  db.create_category("antenna")
end
names = ["GATE_AREA", "DIODES_AREA", "RATIO"]
a_ids = names.map { |name| a.user_tag_id(name) }
b_ids = names.reverse.map { |name| b.user_tag_id(name) }
a_system = a.tag_id("RATIO")
b_system = b.tag_id("RATIO")
a_flag = a.user_tag_id("flag")
b_flag = b.user_tag_id("flag")
item = b.create_item(b.cell_by_qname("top").rdb_id, b.category_by_path("antenna").rdb_id)
expected = names.zip([11.0, 22.0, 33.0])
expected.each do |name, number|
  value = RBA::RdbItemValue.new(number)
  value.tag_id = b.user_tag_id(name)
  item.add_value(value)
end
value = RBA::RdbItemValue.new(44.0)
value.tag_id = b_system
item.add_value(value)
item.add_value(RBA::DBox.new(0, 0, 1, 2))
item.add_tag(b_flag)
item.comment = "preserve this"
a.merge(b)
merged = a.each_item.to_a.fetch(0)
values = merged.each_value.to_a
observed = values.select { |v| v.is_float? }.map { |v| [a.tag_name(v.tag_id), v.float, v.tag_id] }
puts "observed=#{observed.inspect}"
expected.each_with_index do |(name, number), index|
  value = values[index]
  raise "wrong value tag #{name}: #{a.tag_name(value.tag_id)}" unless value.tag_id == a.user_tag_id(name)
  raise "wrong number" unless value.float == number
end
raise "lost system/user distinction" unless values[3].tag_id == a_system && values[3].float == 44.0
raise "lost geometry" unless values[4].is_box? && values[4].tag_id == 0 && values[4].box.to_s == "(0,0;1,2)"
raise "lost flag" unless merged.has_tag?(a_flag)
raise "lost comment" unless merged.comment == "preserve this"
a.save($report) if $report
puts "MERGE_VALUE_TAG_REGRESSION_PASS"
