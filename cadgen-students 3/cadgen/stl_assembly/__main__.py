"""python -m cadgen.stl_assembly --reference assembly.stl --parts folder --output result"""
import argparse
from .geometry import Settings
from .workflow import assemble


def main(argv=None):
    parser=argparse.ArgumentParser(description='STL-компоненты + собранный STL-эталон → координаты и порядок сборки')
    parser.add_argument('--reference',required=True)
    parser.add_argument('--parts',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--max-seconds',type=float,default=90)
    parser.add_argument('--tolerance',type=float,default=0)
    parser.add_argument('--samples',type=int,default=256)
    parser.add_argument('--path-steps',type=int,default=20)
    args=parser.parse_args(argv)
    report=assemble(args.reference,args.parts,args.output,Settings(max_seconds=args.max_seconds,
        tolerance=args.tolerance,samples=args.samples,path_steps=args.path_steps),progress=lambda s:print(s,flush=True))
    print(report['status'])
    return 0 if report['saved_geometry_matched_within_tolerance'] else 2


if __name__=='__main__': raise SystemExit(main())
