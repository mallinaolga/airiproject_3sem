"""Render the actual exported STEP solids for visual inspection (no regeneration).

Usage: python examples/test/preview_rotation.py <generated model folder>
"""
from pathlib import Path
import sys
import json
import numpy as np
import cadquery as cq
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection


def main():
    root = Path(sys.argv[1])
    report_path = next(root.glob("*/trajectories/trajectories.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    for step in report["steps"]:
        if not step.get("arrow_solid_count"):
            continue
        shape = cq.importers.importStep(str(report_path.parent/step["step_file"])).val()
        vertices, faces = shape.tessellate(.3, .4)
        vertices = np.array([v.toTuple() for v in vertices])
        triangles = vertices[np.array(faces)]
        lo, hi = vertices.min(axis=0), vertices.max(axis=0)
        fig = plt.figure(figsize=(14, 8), facecolor="white")
        for index, azimuth in enumerate((35, 125), 1):
            ax = fig.add_subplot(1, 2, index, projection="3d")
            ax.add_collection3d(Poly3DCollection(triangles, facecolors="#438caf", shade=True,
                                                zsort="average"))
            padding = np.maximum((hi-lo)*.05, 1)
            ax.set_xlim(lo[0]-padding[0], hi[0]+padding[0])
            ax.set_ylim(lo[1]-padding[1], hi[1]+padding[1])
            ax.set_zlim(lo[2]-padding[2], hi[2]+padding[2])
            ax.set_box_aspect(hi-lo+2*padding)
            ax.view_init(elev=25, azim=azimuth)
            ax.set_axis_off()
        fig.suptitle(step["step_file"]+"\nActual STEP geometry — two views", fontsize=13)
        path = report_path.parent/(Path(step["step_file"]).stem+"_preview.png")
        fig.savefig(path, dpi=120, bbox_inches="tight")
        plt.close(fig)
        print(path, flush=True)


if __name__ == "__main__":
    main()
