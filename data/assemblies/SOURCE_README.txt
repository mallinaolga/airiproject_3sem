SAMPLED ASSEMBLY STL DATASETS
Prepared 2026-12-06. Random seed: 20261206.
300 assemblies and 3452 individual part STL files.

DIRECTORY LAYOUT
part_processing/1 ... 100/
fusion360/1 ... 100/
asap/1 ... 100/
Every numbered folder contains assembly.stl and part_1.stl ... part_N.stl.

GEOMETRY
All meshes are binary STL. Parts remain in the assembled coordinate frame.
assembly.stl concatenates the same positioned part triangles; it is not a Boolean union.
Internal/contact surfaces are retained. Meshes were not repaired or independently centered.
Repeated physical occurrences are exported as separate part files.
The sources are not guaranteed watertight or suitable for direct manufacturing.

SAMPLING
Part-processing: 100 configurations sampled without replacement from 180 multipart configurations.
ASAP: uniform shuffled selection across all 2146 train/test assembly folders, without replacement.
Fusion 360: first randomly chose archive shard 09 from 11 shards, then shuffled its 751 assemblies
and retained the first 100 validated multipart candidates. This is cluster sampling, not an
independent simple random sample of all 8251 assemblies. Rejected candidates are recorded.
The datasets can overlap in upstream source designs; cross-dataset independence is not promised.

UNITS
Fusion 360: centimeters, unchanged from source. Part-processing and ASAP: original coordinate
values preserved, physical units not asserted. STL itself has no units; no common rescaling applied.

SOURCE DETAILS
Part-processing live dataset v2 has individual STL parts but lacks the whole-assembly meshes
advertised in its README; the whole meshes here are generated from the source-positioned parts.
Fusion 360 whole and per-body OBJs use independent tessellation. Exported part placements were
screened against the provided assembly.obj using bounds, area and sampled surface distances.
ASAP final-state transforms were applied according to its official loader.

VALIDATION
Exactly 100 distinct numbered folders per dataset, >=2 parts each; complete sequential part names; valid binary STL lengths and finite vertices/normals; assembly triangle vertices exactly equal the concatenation of part triangle vertices in numeric part order.
The ZIP was also checked for CRC errors after creation.
manifest.json contains source IDs, per-part mapping, transforms, sampling details, checksums,
conversion notes, and dataset-specific validation results.

LICENSES
This is a modified sample collection, not an official release of any source dataset.
Fusion 360 samples are restricted to non-commercial research. See SOURCE_LICENSES.txt.

COUNTS
part_processing: 100 assemblies, 587 parts, 52657508 uncompressed STL bytes
fusion360: 100 assemblies, 1999 parts, 171836816 uncompressed STL bytes
asap: 100 assemblies, 866 parts, 232233744 uncompressed STL bytes
