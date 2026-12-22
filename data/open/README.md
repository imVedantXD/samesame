# Open data used in docs/RESULTS.md, section 11

A snapshot of two open sources, downloaded on 22 December 2026 with
`python scripts/real_places.py fetch`. `SOURCE.json` records the areas, the selections and the
time of the download.

| File | What it holds | Source and licence |
|---|---|---|
| `osm.jsonl.gz` | 3,809 hotels and attractions in the fourteen cities of the simulator that carry a name and a `wikidata` tag | © OpenStreetMap contributors, [Open Database License](https://www.openstreetmap.org/copyright) (ODbL 1.0), through the Overpass API |
| `wikidata.jsonl.gz` | 10,572 items: every hotel, museum, attraction, zoo, aquarium, gallery, palace and castle in the same areas (`in_class: true`), and the other items that the objects above point at (`in_class: false`) | [Wikidata](https://www.wikidata.org), CC0, through the Wikidata Query Service |

One line is one record, as JSON.

- OpenStreetMap: `id`, `vertical`, `city`, `name`, `name_en`, `kind`, `lat`, `lon`, `stars`,
  `street`, `housenumber`, `wikidata_tag` (the tag as written) and `wikidata` (the item that tag
  leads to today: 17 tags name an item that Wikidata has since merged into another one).
- Wikidata: `id`, `vertical`, `city`, `label_en`, `lat`, `lon`, `address`, `in_class`.

The `wikidata` field is the ground truth of the test. The matcher never gets it:
`tests/test_real_places.py` checks that. Records with `in_class: false` are not given to the
matcher either; they only name the tagged item in the list of merges against the tag.

`osm.jsonl.gz` is a database derived from OpenStreetMap and stays under the ODbL: if you pass it
on, keep this notice. The licence of the SameSame code does not apply to the files in this folder.
