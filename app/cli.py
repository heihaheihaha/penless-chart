"""Reproducible import/process commands for local workflows and integration tests."""
import argparse
import json
from pathlib import Path
from .projects import ProjectManager
from .processing import process_library
from .server import Store
from .font_plan import build_font_plan, write_font_plan

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--data-dir',type=Path,default=Path('data'))
    commands=parser.add_subparsers(dest='command',required=True)
    imp=commands.add_parser('import')
    imp.add_argument('source',type=Path);imp.add_argument('--name',default='')
    imp.add_argument('--reference',type=Path)
    imp.add_argument('--engine',choices=['auto','embedded','tesseract','none'],default='auto')
    commands.add_parser('list')
    process=commands.add_parser('process');process.add_argument('project_id',default='default',nargs='?')
    font=commands.add_parser('font-plan');font.add_argument('project_id',default='default',nargs='?');font.add_argument('--text',type=Path);font.add_argument('--out',type=Path,default=Path('output/font-plan'))
    args=parser.parse_args();manager=ProjectManager(args.data_dir)
    if args.command=='import':
        pid,state=manager.create(args.source.read_bytes(),args.source.name,args.name,args.reference.read_text(encoding='utf-8') if args.reference else '',args.engine)
        print(json.dumps({'project_id':pid,'pages':len(state['pages']),'candidates':len(state['regions']),'warnings':state['warnings']},ensure_ascii=False))
    elif args.command=='list':print(json.dumps(manager.list(),ensure_ascii=False,indent=2))
    elif args.command=='font-plan':
        store=Store(manager.resolve(args.project_id))
        plan=build_font_plan(store.read(),args.text.read_text(encoding='utf-8') if args.text else '')
        print(write_font_plan(plan,args.out).resolve())
    else:
        store=Store(manager.resolve(args.project_id));index=process_library(store.read(),store.data)
        print(json.dumps({'glyphs':len(index['glyphs']),'source_revision':index['source_revision']},ensure_ascii=False))

if __name__=='__main__':main()
