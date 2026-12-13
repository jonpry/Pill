#!/usr/bin/python

#Copyright (C) 2019 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.
#
#Pill is distributed in the hope that it will be useful,
#but WITHOUT ANY WARRANTY; without even the implied warranty of
#MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#GNU General Public License for more details.
#
#You should have received a copy of the GNU General Public License
#along with Pill.  If not, see <http://www.gnu.org/licenses/>.

import re
import numpy as np
import sys
import types
import dis
import pdb
import inspect
import traceback
import bisect
import tools
import hashlib
import os
import marshal
import copyreg
import json
import pickle
import context
from tools import Lazy
from tools import SkillList
from types import FunctionType
from functools import wraps
from parsimonious.grammar import Grammar, Literal
from parsimonious.nodes import NodeVisitor, Node
from assembler.assembler import Code, Compare, dump, CO_VARARGS, CO_VARKEYWORDS
from dis import dis
from runtime import getsqg, setsqg, sqg_ref
import props
from props import BooleanProperty

sys.setrecursionlimit(100*1000)

def flatten(items):
    for x in items:
        print(x)
        if (hasattr(x, '__iter__') or hasattr(x, '__getitem__')) and not isinstance(x, (str, bytes)):
            print("it")
            for sub_x in flatten(x):
                yield sub_x
        else:
            yield x

grammar = r"""
     block       = ws? stmts
     procedure   = PROCEDURE ws? LPAR ws? identifier ws? LPAR ws? (identifier ws?)* string? ws? (param_spec/old_optional)? RPAR ws? stmts RPAR
     old_optional= OPTIONAL ws? LPAR ((identifier/NIL) ws? RPAR)*
     param_spec  = (param_kw ws? (param_item ws?)*)+
     param_kw    = OPTIONAL / KEY / REST / AUX
     param_item  = param_default / identifier
     param_default = LPAR ws? (identifier/NIL) ws? (assign ws?)? RPAR
     identifier  = !((reserved ) (ws/RPAR/EQU/PLUS/MINUS/RBR/BANG/TILDA/LT/GT/DOT/LPAR)) ~r"(?:[a-zA-Z_]|\\.)(?:[a-zA-Z_0-9\?]|\\.)*"
     reserved    = IF / ELSE / THEN / FOR / PROCEDURE / WHEN / LET / UNLESS / CASE / NIL / FOREACH / SETOF / EXISTS / FORALL / TAU / RETURN / COND / WHILE / OPTIONAL / KEY / REST / AUX / PROG / LAMBDA / LIST / SETOF
     list        = LPAR (listelem ws?)* RPAR
     assoc_list_elem  = identifier ws? listelem ws?
     assoc_list  = LPAR ws? NIL ws? (assoc_list_elem ws?)+ RPAR
     keyword_func= LPAR func_name ws? ((Q identifier ws?)? tuple ws?)* RPAR
     func_call2  = func_name LPAR ws? ((Q identifier ws?)? tuple ws?)* RPAR
 
     func_name   = "fixp" / "bar" / "bam"
     listelem    = assign/assoc_list/list  
     ifthen      = THEN ws? stmts ws? (ELSE ws? stmts?)?
     ifstmt      = stmt (ws? (ELSE ws?)? stmt)?
     if          = IF LPAR ws? assign ws?  (ifthen/ifstmt) ws? RPAR
     while       = WHILE LPAR ws? assign ws? stmts RPAR
     when        = WHEN LPAR ws? assign ws? stmts RPAR
     unless      = UNLESS LPAR ws? assign ws? stmts RPAR
     case        = CASE LPAR ws? assign ws? case_list RPAR
     exists      = EXISTS LPAR identifier ws? ororexpr ws? assign RPAR
     forall      = FORALL LPAR identifier ws? ororexpr ws? assign RPAR
     setof       = SETOF LPAR identifier ws? ororexpr ws? assign RPAR
     foreach     = FOREACH LPAR identifier ws? assign ws? stmts RPAR
     for         = FOR LPAR identifier ws? assign ws? assign ws? stmts RPAR
     cond        = COND LPAR (LPAR ((assign ws? stmts? ws?)/TAU) RPAR)+ RPAR
     case_list   = LPAR (list / assign) ws? stmts ws? RPAR case_list?
     proglet     = (PROG/LET) LPAR ((LPAR (let_var ws?)* RPAR)/(NIL ws?)) stmts ws? RPAR
     let_var     = (LPAR ws? identifier ws? assign ws? RPAR) / identifier
     lambda      = LAMBDA ws LPAR (identifier ws?)* RPAR ws? stmt ws? 
     lambda2     = LAMBDA LPAR ws? LPAR (identifier ws?)* RPAR ws? stmt ws? RPAR
     nulllist    = LIST ws?

     return      = RETURN (LPAR assign? RPAR)?
     number      = ~'\d+\.?\d*' ~"[u]|e-?[0-9]+"?
     string      = '"' ~r'\\.|[^\"\\]*'* '"'
     stmt        = procedure / proglet / if / case / when / unless / while / foreach / for  / assign / return / cond / exists / forall / setof / assoc_list / list 
     stmts       = stmt ws? stmts?
      

     value      = (keyword_func/func_call2/if/when/unless/case/cond/foreach/for/while/exists/forall/setof/identifier/number/string/NIL/TAU/proglet/lambda/lambda2/nulllist) ws?

 
     vexpr      = (LPAR assign RPAR) / value
     aryexpr    = vexpr ws? (LBR assign RBR)?
     bitexpr    = aryexpr ws? ( LT assign GT )?
     rangeexpr  = bitexpr ws? ( LT assign COLON assign GT)?
     quoteexpr  = (PRIME (assoc_list/list/qlist/rangeexpr)) / rangeexpr
     qlist      = LPAR ws? (qitem ws?)* RPAR
     qitem      = qlist / string / ~r"[^\s()\"]+"
     dotexpr    = DOT? quoteexpr
     getrefexpr = dotexpr (DOT dotexpr)*
     derefexpr  = getrefexpr (ARROW getrefexpr)*
     lderefexpr = derefexpr (SARROW derefexpr)*
     princexpr = INC? lderefexpr
     poincexpr = princexpr INC?
     prdecexpr = DEC? poincexpr
     podecexpr = prdecexpr DEC?
     negexpr   = MINUS? podecexpr
     notexpr   = BANG? negexpr
     bnotexpr  = TILDA? notexpr 
     expexpr  = bnotexpr (EXP bnotexpr)*
     mulexpr  = expexpr  (STAR expexpr)*
     divexpr  = mulexpr  (DIV mulexpr)*
     plusexpr = divexpr  (PLUS divexpr)*
     diffexpr = plusexpr (MINUS plusexpr)*
     lsexpr   = diffexpr (LEFT diffexpr)*
     rsexpr   = lsexpr (RIGHT lsexpr)*
     ltexpr   = rsexpr (LT rsexpr)*
     gtexpr   = ltexpr (GT ltexpr)*
     leexpr   = gtexpr (LE gtexpr)*
     geexpr   = leexpr (GE leexpr)*
     eqexpr   = geexpr (EQUEQU geexpr)*
     neqexpr  = eqexpr    (BANGEQU eqexpr)*
     bandexpr = neqexpr   (AND neqexpr)*
     bnandexpr= bandexpr  (NAND bandexpr)*
     bxorexpr = bnandexpr (HAT bnandexpr)*
     bxnorexpr = bxorexpr (XNOR bxorexpr)*
     borexpr  = bxnorexpr (OR bxnorexpr)*
     bnorexpr = borexpr (NOR borexpr)*
     andandexpr  = bnorexpr (ANDAND andandexpr)?
     ororexpr    = andandexpr (OROR ororexpr)?
     tuple       = ororexpr (ws? COLON ororexpr ws?)?
     assign      = tuple (EQU assign)?


     OPTIONAL    = "\\@optional" / "@optional"
     KEY         = "\\@key" / "@key"
     REST        = "\\@rest" / "@rest"
     AUX         = "\\@aux" / "@aux"
     TAU = "t" ws?
     IF = "if"
     ELSE = "else"
     THEN = "then"
     FOR = "for"
     PROCEDURE = "procedure"
     WHEN = "when"
     LET = "let"
     UNLESS = "unless"
     CASE = "case"
     PROG = "prog"
     NIL = "nil"
     FOREACH = "foreach"
     SETOF = "setof"
     EXISTS = "exists"
     FORALL = "forall"
     RETURN = "return"
     COND = "cond"
     WHILE = "while"
     LAMBDA = "lambda"
     LIST = "list"
     SETOF = "setof"

     LPAR        = "(" ws?
     RPAR        = ")" ws?
     STAR  = "*" ws?
     DIV   = "/" ws?
     MOD   = "%" ws?
     PLUS  = "+" ws?
     MINUS = "-" ws?
     LEFT  = "<<" ws?
     RIGHT = ">>" ws?
     LE    = "<=" ws?
     GE    = ">=" ws?
     LT    = "<" ws?
     GT    = ">" ws?
     EQUEQU = "==" ws?
     BANGEQU = "!=" ws?
     NAND  = "~&" ws?
     XNOR  = "~^" ws?
     NOR   = "~|" ws?
     AND   = "&" ws?
     OR    = "|" ws?
     ANDAND = "&&" ws?
     OROR   = "||" ws?
     INC    = "++" ws?
     DEC    = "--" ws?
     TILDA  = "~" ws?
     BANG  = "!" ws?
     HAT   = "^" ws?
     EQU   = "=" ws?
     LBR   = "[" ws?
     RBR   = "]" ws?
     EXP   = "**" ws?
     COLON = ":" ws?
     PRIME = "'" ws?
     Q     = "?"
     ARROW = "->" ws?
     SARROW = "~>" ws?
     DOT   = "."
     ws    = (~"\s+"/(";" ~r"[^\n]*"))+
     """

verbose_visit=False
lambda_count=0
class Visitor(NodeVisitor):
    def __init__(self,breaks,useSkl,filename):
        self.c = Code()
        self.c.co_argcount = 0
        self.c.co_varnames = []
        self.c.co_firstlineno = 1
        self.c.co_filename = filename;
        self.code_stack = [self.c]
        self.locals = []
        self.returns = []
        self.blocks = 0
        self.useSkl = useSkl
        self.breaks = breaks
        self.filename = filename
        self.unwrapped_exceptions = (Exception)

        comps = { "eqexpr" : "==", "neqexpr" : "!=", "ltexpr" : "<", "leexpr" : "<=", "gtexpr" : ">", "geexpr" : ">="}
        for k,v in comps.items():
           setattr(self, "visit_" + k, types.MethodType(lambda self, node, children, v=v: self.compexpr(node,children,v), self))
      
        binary = { "bandexpr" : [Code.BINARY_AND],      "plusexpr" : [Code.BINARY_ADD], "diffexpr" : [Code.BINARY_SUBTRACT],
                   "borexpr"  : [Code.BINARY_OR],       "bxorexpr" : [Code.BINARY_XOR],  "divexpr" : [lambda c: (c.LOAD_GLOBAL('_sdiv'), c.ROT_THREE(), c.CALL_FUNCTION(2))], 
                   "mulexpr"  : [Code.BINARY_MULTIPLY],  "expexpr" : [Code.BINARY_POWER], "rsexpr" : [Code.BINARY_RSHIFT],
                   "lsexpr"   : [Code.BINARY_LSHIFT],
                   "bnorexpr" : [Code.BINARY_OR, Code.UNARY_INVERT],
                   "bnandexpr": [Code.BINARY_AND, Code.UNARY_INVERT],
                   "bxnorexpr": [Code.BINARY_XOR, Code.UNARY_INVERT],
                   "getrefexpr"   : [Code.BINARY_LSHIFT],} #TODO: not implemented
        for k,v in binary.items():
           setattr(self, "visit_" + k, types.MethodType(lambda self, node, children, v=v: self.binexpr(node,children,v), self))
      
        unary = { "negexpr" : [0,Code.UNARY_NEGATIVE,False], "bnotexpr" : [0,Code.UNARY_INVERT,False], "notexpr" : [0,Code.UNARY_NOT,True],
                  "dotexpr" : [0,Code.UNARY_NEGATIVE,False]}

        for k,v in unary.items():
           setattr(self, "visit_" + k, types.MethodType(lambda self, node, children, v=v: self.unaexpr(node,children,v), self))

        incdec = {"podecexpr" : [1,-1], "prdecexpr" : [0,-1], #TODO inc/dec not implemented yet
                  "poincexpr" : [1,+1], "princexpr" : [0,+1]}

        for k,v in incdec.items():
           setattr(self, "visit_" + k, types.MethodType(lambda self, node, children, v=v: self.incexpr(node,children,v), self))

        logical = { "andandexpr" : [Code.POP_JUMP_IF_FALSE, False,False]}
        for k,v in logical.items():
           setattr(self, "visit_" + k, types.MethodType(lambda self, node, children, v=v: self.logicexpr(node,children,v), self))

        nulls = ["rangeexpr", "bitexpr", "listelem"]
        for k in nulls:
           setattr(self, "visit_" + k, types.MethodType(lambda self, node, children, v=v: self.nullexpr(node,children,v), self))

    def compexpr(self, node, children, op):
       def gen_compexpr(ref=False,children=children,op=op):
          r = children[0](ref=ref)
          #print node.expr_name
          if children[1]:
             #dump(self.c.code())
             ps = self.c.stack_size
             for e in children[1]:
                e[1]()
                self.c.COMPARE_OP(op)
             assert(ps == self.c.stack_size and ref==False)
          return r
       return gen_compexpr

    def binexpr(self, node, children, ops):
       def gen_binexpr(ref=False,children=children,node=node,ops=ops):
          r = children[0](ref=ref)
          #is_sub=ops[0] == Code.BINARY_SUBTRACT
          #print node.expr_name
          if children[1]:
             ps = self.c.stack_size
             for e in children[1]:
                e[1]()
                #if is_sub:
                # self.pprint("B: ")
                for op in ops:
                   op(self.c)
             assert(ps == self.c.stack_size and ref==False)
          return r
       return gen_binexpr

    def nullexpr(self, node, children, ops):
       def gen_nullexpr(ref=False,children=children,ops=ops):
          try:
             return children[0](ref=ref)
          except Exception as e:
             print(traceback.format_exc(limit=5))
             print(node.expr_name)
             print(node.text)
             raise CompileError('compile error')

       return gen_nullexpr

    def unaexpr(self, node, children, op):
       def gen_unaexpr(ref=False,children=children,op=op,node=node):
          c = children[(op[0]+1)%2]
          if isinstance(c,list):
             print(node.expr_name)
             assert(False)
             raise CompileError('compile error')
          r = c(ref=ref)          
          if children[op[0]]:
             if op[2]:
               self.coerse()
             op[1](self.c)
          else:
             return r
       return gen_unaexpr

    def incexpr(self, node, children, op):
       def gen_incexpr(ref=False,children=children,op=op,node=node):
          c = children[(op[0]+1)%2]
          if isinstance(c,list):
             print(node.expr_name)
             assert(False)
             raise CompileError('compile error')
          if not children[op[0]]:
             return c(ref=ref)
          postinc = op[0] == 0
       
          c(ref=True)
          #obj,key
          self.c.DUP_TOP()
          #obj,key,key
          self.c.ROT_THREE()
          self.c.ROT_THREE()
          #key,key,obj
          self.c.DUP_TOP()
          #key,key,obj,obj
          self.c.ROT_THREE()
          self.c.ROT_THREE()
          #key,obj,obj,key
          self.c.BINARY_SUBSCR()
          #key,obj,value
          self.c.DUP_TOP()
          #key,obj,value,value
          self.c.LOAD_CONST(op[1])
          self.c.BINARY_ADD()
          #key,obj,value,newvalue
          if postinc:
             self.c.ROT_TWO()
             self.c.POP_TOP()
             #key,obj,newvalue
             self.c.DUP_TOP()
             self.c.STORE_FAST("#temp")   
             self.c.ROT_THREE()
             self.c.LOAD_FAST("#temp")   
             #newvalue,key,obj,newvalue
          else:
             self.c.ROT_TWO()
             #key,obj,newvalue,value
             self.c.STORE_FAST("#temp")
             #key,obj,newvalue
             self.c.BUILD_TUPLE(3)                
             #(key,obj,newvalue)
             self.c.LOAD_FAST("#temp")
             #(key,obj,newvalue),value   
             self.c.ROT_TWO()
             #value,(key,obj,newvalue)
             self.c.UNPACK_SEQUENCE(3)
             #value,key,obj,newvalue

          self.c.ROT_THREE()
          #newvalue,newvalue,key,obj
          self.c.ROT_TWO()
          #newvalue,newvalue,obj,key
          self.c.STORE_SUBSCR()

       return gen_incexpr

    def visit_quoteexpr(self,node,children):
       #quoteexpr  = (PRIME (list/rangeexpr)) / rangeexpr 
       def gen_quoteexpr(ref=False,children=children,node=node):
          if not isinstance(children[0],list):
            return children[0](ref=ref)

          #quoted data: read it as data (lists, symbols, strings, numbers)
          #instead of evaluating it as code
          text = node.text.strip()[1:].strip()
          try:
            runtime.read_datum(text)
          except Exception:
            text = None
          if text is not None:
            self.c.LOAD_GLOBAL('runtime')
            self.c.LOAD_ATTR('read_datum')
            self.c.LOAD_CONST(text)
            self.c.CALL_FUNCTION(1)
            return

          self.c.LOAD_GLOBAL('Lazy')
          self.c.LOAD_CONST(node.text[1:])
          self.c.LOAD_GLOBAL('runtime')
          self.c.LOAD_ATTR('evalstring')
          self.c.CALL_FUNCTION(2)
       return gen_quoteexpr

    def visit_ororexpr(self, node, children):
       def gen_ororexpr(ref=False,children=children):
          #print "gen"
          #print children
          r = children[0](ref=ref)

          if not children[1]:
            return r
 
          self.c.DUP_TOP()
          self.coerse()
          els = self.c.POP_JUMP_IF_FALSE()
          fwd = self.c.JUMP_FORWARD()
          els()
          self.c.POP_TOP()
          children[1][0][1]()
          fwd()
       return gen_ororexpr



    def logicexpr(self, node, children, op):
       #print "parse"
       #print children
       def gen_logicexpr(ref=False,children=children,op=op):
          #print "gen"
          #print children
          r = children[0](ref=ref)

          if not children[1]:
            return r

          self.coerse()
 
          ps = self.c.stack_size
          p2 = op[0](self.c)
          children[1][0][1]()
          self.coerse()
          p1 = op[0](self.c)
          if not op[2]:
             self.c.LOAD_CONST(None if op[1] else True)
          else:
             if op[1]:
                self.c.LOAD_CONST(None)
             else:
                children[1][0][1]()
          done = self.c.JUMP_ABSOLUTE()
          p2()
          p1()
          if not op[2]:
             self.c.LOAD_CONST(None if not op[1] else True)
          else:
             if not op[1]:
                self.c.LOAD_CONST(None)
             else:
                children[1][0][1]()
          done()
          assert(ps == self.c.stack_size and ref==False)
       return gen_logicexpr

    #This interprets boolean according to skill 
    #TODO empty list is treated as false
    def coerse(self):
       #SKILL truth: nil (None), false and the empty list are false
       self.c.LOAD_GLOBAL("_truth")
       self.c.ROT_TWO()
       self.c.CALL_FUNCTION(1)
    def visit_derefexpr(self,node,children):
       def gen_derefexpr(ref=False,node=node,children=children):
          return self.do_deref(ref,node,children)
       return gen_derefexpr

    #TODO: this does not actually work if item is a list
    def visit_lderefexpr(self,node,children):
       def gen_lderefexpr(ref=False,children=children,node=node):
          if children[1]:
             self.c.LOAD_GLOBAL("sqg_ref" if ref == "assign" else "getsqg")
             lde1 = self.c.stack_size
             #pdb.set_trace()
             children[0](ref=True)
             lde2 = self.c.stack_size
             #print node.text + ", Was: " + str(ref) 
             if lde2 - lde1 == 2:
                self.c.BUILD_TUPLE(2)
                self.c.LOAD_GLOBAL('_getprop')
                self.c.ROT_TWO()
                self.c.CALL_FUNCTION(1)
             for i in range(len(children[1])):
                e = children[1][i]
                e[1](ref=True)  
                #stack : object, #vars, label
                self.c.ROT_TWO()
                self.c.POP_TOP()
             self.c.CALL_FUNCTION(len(children[1])+1)
             return "sqg" if ref == "assign" else None
          else:
             return children[0](ref=ref) 
       return gen_lderefexpr

    def do_deref(self,ref,node,children):
          #self.pprint("Dict: ")
          if children[1]:
             #self.c.LOAD_CONST(self.c.stack_size)
             #self.pprint("Stack at lderef enter: ")
             #self.c.POP_TOP()

             lde1 = self.c.stack_size
             #pdb.set_trace()
             children[0](ref=True)
             lde2 = self.c.stack_size
             #print node.text + ", Was: " + str(ref) 
             if lde2 - lde1 == 2:
                #(a->b)->c: read a->b like any property (property lists, nil)
                self.c.BUILD_TUPLE(2)
                self.c.LOAD_GLOBAL('_getprop')
                self.c.ROT_TWO()
                self.c.CALL_FUNCTION(1)
             #stack: obj
             #self.c.LOAD_CONST(self.c.stack_size)
             #self.pprint("Stack at lderef left: ")
             #self.c.POP_TOP()

             for i in range(len(children[1])):
                #self.pprint("Tos4: ")
                #self.c.LOAD_CONST(self.c.stack_size)
                #self.pprint("Stack at lderef get: ")
                #self.c.POP_TOP()
                e = children[1][i]
                #stack is object
                e[1](ref=True)  
                #self.c.LOAD_CONST(self.c.stack_size)
                #self.pprint("Stack at lderef getdone: ")
                #self.c.POP_TOP()
                #stack : object, #vars, label
                self.c.ROT_TWO()
                #stack : object, label, #vars
                self.c.POP_TOP()
                #stack : object, label
                self.c.ROT_TWO()
                #self.pprint("Obj: ")
                self.c.ROT_TWO()
                #self.pprint("Idx: ")
                self.c.LOAD_CONST(ref)
                #self.pprint("Ref: ")
                self.c.POP_TOP()
                if i == len(children[1])-1 and ref:
                   pass
                else: 
                   #obj->name: nil when obj is nil or has no such property
                   self.c.BUILD_TUPLE(2)
                   self.c.LOAD_GLOBAL('_getprop')
                   self.c.ROT_TWO()
                   self.c.CALL_FUNCTION(1)
                #stack new object
          else:
             return children[0](ref=ref)

    def visit_aryexpr(self,node,children):
       #aryexpr    = vexpr ws? (LBR ororexpr RBR)?
       def gen_aryexpr(ref=False,node=node,children=children):
          if children[2]:
             children[0](ref=False)
             children[2][0][1]()
             #print ref
             if not ref:
                self.c.BINARY_SUBSCR()
          else:
             return children[0](ref=ref)
       return gen_aryexpr

    def visit_vexpr(self,node,children):
       def gen_vexpr(ref=False,node=node,children=children):
          if hasattr(children[0],"__len__"):
             r = children[0][1](ref=ref)
             return r
          r = children[0](ref=ref)
          assert(r != "sqg")
          return r
       #print "v: " + str(gen)
       return gen_vexpr

    def visit_tuple(self,node,children):
       #tuple       = ororexpr (ws? COLON ororexpr ws?)?
       def gen_tuple(ref=False,node=node,children=children):
          r = children[0](ref=ref)
          if children[1]:       
             children[1][0][2](ref=ref)
             self.c.BUILD_LIST(2)
          return r
       return gen_tuple

    def do_return(self):
       #for i in range(self.blocks):
       #   self.c.POP_BLOCK()
       #TODO: pop block doesn't work here because of strange bytecodeassembler behavior, not sure if interpreter cares

       for i in range(self.c.stack_size-1):
          self.c.ROT_TWO()
          self.c.POP_TOP()
       #leave the prog/let scopes opened inside this procedure (innermost
       #first): the jump skips their PopVars
       base = self.scope_base[-1] if getattr(self, 'scope_base', None) else 0
       for scope in reversed(self.locals[base+1:]):
          self.c.LOAD_GLOBAL('PopVars')
          for e in scope:
             self.c.LOAD_CONST(e)
          self.c.BUILD_LIST(len(scope))
          self.c.CALL_FUNCTION(1)
          self.c.POP_TOP()
       self.returns.append(self.c.JUMP_ABSOLUTE())


    def visit_return(self,node,children):
       #return      = RETURN (LPAR assign? RPAR)?
        def gen_return(node=node,children=children):
           #print "return: " + str(self.c.stack_size)
           if children[1] and children[1][0][1]:
              children[1][0][1][0]()
           else:
              self.c.LOAD_CONST(None)
           if not getattr(self.c, 'prog_level', 0):
              #outside any prog of this function (e.g. a loop body the
              #compiler made a closure): return from the enclosing prog
              self.c.LOAD_GLOBAL('_nonlocal_return')
              self.c.ROT_TWO()
              self.c.CALL_FUNCTION(1)
           self.do_return()
        return gen_return

    def visit_number(self, node, children):
       def gen_number(ref=False,node=node):
          v = float(children[0].text)
          if children[1]:
             #print "suffix"
             t = children[1][0].text
             if t == "u":
                v *= 1e-6
             elif t[0] == "e":
                m = children[0].text
                m+=t
                v = float(m)
             else:
                print(t)
                assert(False)
                raise CompileError('compile error')
          else:
             try:
                v = int(children[0].text)
             except:
                pass
          self.c.LOAD_CONST(v)
       return gen_number

    def visit_string(self, node, children):
       def gen_string(ref=False,node=node):
          t = node.text[1:][:-1]
          t = t.encode('UTF-8').decode('unicode_escape')
          self.c.LOAD_CONST(t)
       return gen_string

    def visit_identifier(self,node,children):
       def gen_identifier(ref=False,children=children):
          return ("identifier",children[1].text)
       return gen_identifier

    def visit_func_name(self,node,children):
       def gen_func_name(ref=False,children=children):
          return ("identifier",children[0].text)
       return gen_func_name

    def visit_keywordfunc(self,node,children):
       def gen_keywordfunc(ref=False,children=children):
          #print keywordfunc()
          self.c.LOAD_CONST(-4) #TODO
       return gen_keywordfunc

    #keyword_func= LPAR func_name ws? ((Q identifier ws?)? ororexpr ws?)+ RPAR
    def kwfunc(self,ident,node,children):
       def gen_kwfunc(ref=False,ident=ident,node=node,children=children):
          self.c.set_lineno(bisect.bisect_left(self.breaks,node.start))
 
          ps = self.c.stack_size

          self.c.LOAD_FAST('#procs')
          self.c.LOAD_CONST(children[ident]()[1])
          self.c.BINARY_SUBSCR()
          keywords = []
          positional = []

          for e in children[3] or []:      #None for a call without arguments
             if e[0]:
                keywords.append((e[0][0][1]()[1],e[1]))
             else:
                positional.append(e[1])

          for e in positional:
             e()

          for k,v in keywords:
             v()

          for k,v in keywords:
             self.c.LOAD_CONST(k)
          self.c.BUILD_TUPLE(len(keywords))

          if not(self.c.stack_size == ps + 2 + len(positional) + len(keywords)):
             print("Error building call for: " + children[ident]()[1])
             print("Pos: " + str(len(positional)) + ", KW: " + str(len(keywords)))

             print("Got: " + str(self.c.stack_size))
             print("Expected: " + str(ps + 2 + len(positional) + len(keywords)))

             assert False 
          self.c.CALL_FUNCTION_KW(len(positional),len(keywords)) 

          assert(ps+1 == self.c.stack_size)

       return gen_kwfunc

    def visit_keyword_func(self,node,children):
       print("visit keyword_func: " + str(children[1]()))
       return self.kwfunc(1,node,children)

    def visit_func_call2(self,node,children):
       #func_call2  = identifier LPAR ws? (Q identifier ws? (ororexpr/list) ws?)+ RPAR
       print("visit func call 2: " + str(children[0]()))
       return self.kwfunc(0,node,children)

    def visit_let_var(self,node,children):
       #let_var = (LPAR ws? identifier ws? assign ws? RPAR) / identifier
       c = children[0]
       if isinstance(c, list):
          return (c[2]()[1], c[4])
       return (c()[1], None)

    def visit_proglet(self,node,children):
       # (PROG/LET) LPAR ((LPAR (identifier ws?)* RPAR)/NIL) stmts ws? RPAR

       def gen_proglet(ref=False,node=node,children=children):
          names, inits = [], []
          if children[2][0][1]:
             for e in children[2][0][1]:
                name, init = e[0]
                names.append(name)
                if init:
                   inits.append((name, init))

          #(var init): evaluate the initial values in the enclosing scope
          for name, init in inits:
             init()

          self.locals.append(names)

          #init and push var
          self.c.LOAD_GLOBAL('PushVars')
          for e in self.locals[-1]:
             self.c.LOAD_CONST(e)
          self.c.BUILD_LIST(len(self.locals[-1]))
          self.c.CALL_FUNCTION(1)
          self.c.POP_TOP()  

          for name, init in reversed(inits):
             self.c.LOAD_FAST('#vars')
             self.c.LOAD_CONST(name)
             self.c.STORE_SUBSCR()

          #print "l: " + str(len(self.locals[-1]))
          #print self.c.stack_size

          self.c.LOAD_CONST(None) #Nil is default return value
          is_prog = node.text.lstrip().startswith('prog')
          if is_prog:
             self.c.prog_level = getattr(self.c, 'prog_level', 0) + 1
             self.c.has_prog = True
          children[3]()
          if is_prog:
             self.c.prog_level -= 1
          #TODO: returns should point here but need a stack of stack target sizes first 
          #restore var
          try:
             #one PopVars call with all the prog's locals, then leave the scope
             self.c.LOAD_GLOBAL('PopVars')
             for e in self.locals[-1]:
                self.c.LOAD_CONST(e)
             self.c.BUILD_LIST(len(self.locals[-1]))
             self.c.CALL_FUNCTION(1)
             self.c.POP_TOP()
          except AssertionError as e:
              print(str(e))
              print(traceback.format_exc(limit=5))
              print(node.text)
              print("possible dead code")
          self.locals = self.locals[:-1]
       return gen_proglet

    def visit_let(self,node,children):
       # LET LPAR (identifier ws?)* stmts RPAR
       def gen_let(ref=False,node=node,children=children):
          self.c.LOAD_CONST(None)
          children[3]()
       return gen_let

    def visit_list(self,node,children):
       def gen_list(ref=False,node=node,children=children):
           if not children[1]:
                #self.c.LOAD_GLOBAL('SkillList')
                self.c.BUILD_LIST(0)
                #self.c.CALL_FUNCTION(1,0)
           else:
             cnt=0
             if len(children[1]) == 1:
                if self.useSkl:
                   self.c.LOAD_GLOBAL('SkillList')
                children[1][0][0](ref=ref)
                self.c.BUILD_LIST(1)
                if self.useSkl:
                   self.c.CALL_FUNCTION(1)
                return


             for e in children[1]:
                e[0]()
                if cnt==0:
                   self.c.DUP_TOP()
                else:
                   self.c.ROT_TWO()
                cnt+=1 
             
             self.c.POP_TOP()
             self.c.BUILD_LIST(cnt)

             #TODO collapse list of one item
 
             #dump(self.c.code())
             #print "list"
             #exit(0)
       return gen_list

    def visit_assoc_list(self,node,children):
#  LPAR ws? NIL ws? (assoc_list_elem ws?)+ RPAR

       def gen_assoc_list(ref=False,node=node,children=children):
          cnt=len(children[4])

          for i in range(cnt):
             children[4][i][0]()
             
          self.c.BUILD_MAP(cnt)
       return gen_assoc_list

    def visit_assoc_list_elem(self,node,children):
#  identifier ws? listelem ws?

       def gen_assoc_list_elem(ref=False,node=node,children=children):
          self.c.LOAD_CONST(children[0]()[1])   
          children[2]()

       return gen_assoc_list_elem

    def visit_nulllist(self, node, children):
        def gen_nulllist(ref=False,node=node,children=children):
           self.c.LOAD_CONST(None)

        return gen_nulllist

    def visit_value(self, node, children):
        def gen_value(ref=False,node=node,children=children):
           #print children
           self.c.set_lineno(bisect.bisect_left(self.breaks,node.start))

           if "".join(node.text.split()) == "t":
              self.c.LOAD_CONST(True)
              return

           if "".join(node.text.split()) == "nil":
              self.c.LOAD_CONST(None)
              return

           if not callable(children[0][0]):
              print(node.text)
              assert(False)
              raise CompileError('compile error')
           r = children[0][0](ref=ref)
           if r:
              #print "ss1: " + str(self.c.stack_size)

              #print r[1]
              self.c.LOAD_FAST('#vars')
              self.c.LOAD_CONST(r[1])
              #print "ss2: " + str(self.c.stack_size)

              if not ref:
                 self.c.BINARY_SUBSCR()

              #self.pprint("Ret: ")


        return gen_value

    def visit_while(self,node,children):
       #WHEN LPAR ws? ororexpr ws? stmts RPAR
       def gen_while(ref=False,node=node,children=children):
          self.gen_cond(node,children[3],children[5],None,True)
       return gen_while

    def visit_when(self,node,children):
       #WHEN LPAR ws? ororexpr ws? stmts RPAR
       def gen_when(ref=False,node=node,children=children):
          self.gen_cond(node,children[3],children[5],None)
       return gen_when

    def visit_unless(self,node,children):
       #WHEN LPAR ws? ororexpr ws? stmts RPAR
       def gen_unless(ref=False,node=node,children=children):
          self.gen_cond(node,children[3],None,children[5])
       return gen_unless
  
    def gen_cond(self,node,cond,th_code,el_code,loop=False):
        self.c.LOAD_CONST(None)
        ps = self.c.stack_size
        if loop:
           tgt = self.c.curPos()
        cond()
        self.coerse()
        els = self.c.POP_JUMP_IF_FALSE()     
        #if code
        if th_code:
           th_code()
        done = None           
        try:
           if loop:
              self.c.JUMP_ABSOLUTE(tgt)
           else:
              done = self.c.JUMP_ABSOLUTE()        
        except Exception as e:
           print(str(e))
           print(node.text)
           print("dead code")
        els()
        #else code
        if el_code:
           el_code()
        if done:
           done()
        if self.c.stack_size is None:
           #both branches left (return/go): what follows is unreachable,
           #carry on at the level the if started with
           self.c.stack_size = ps
        if(ps!=self.c.stack_size):
           print(ps)
           print(self.c.stack_size)
           print(node.text)
           assert(False)
           raise CompileError('compile error')
        self.c.LOAD_CONST(None)
        self.c.POP_TOP()

    def visit_cond(self,node,children):
       #  COND LPAR (LPAR ((assign ws? stmts ws?)/TAU) RPAR)+ RPAR
       #the value of the first clause whose test holds (its last statement,
       #or the test's value for a clause without statements); nil if none
       def gen(ref=False,node=node,children=children):
          self.c.LOAD_CONST(None)
          ps = self.c.stack_size
          ends = []
          for e in children[2]:
             e = e[1][0]
             if not isinstance(e, (list, tuple)) or len(e) < 3:
                #(t): true
                self.c.POP_TOP()
                self.c.LOAD_CONST(True)
                ends.append(self.c.JUMP_ABSOLUTE())
                self.c.stack_size = ps
                break
             body = e[2]
             if isinstance(body, (list, tuple)):
                body = body[0] if body else None
             if body:
                e[0]()
                self.coerse()
                nxt = self.c.POP_JUMP_IF_FALSE()
                body()
                ends.append(self.c.JUMP_ABSOLUTE())
                nxt()
             else:
                e[0]()
                self.c.DUP_TOP()
                self.coerse()
                nxt = self.c.POP_JUMP_IF_FALSE()
                self.c.ROT_TWO()
                self.c.POP_TOP()
                ends.append(self.c.JUMP_ABSOLUTE())
                nxt()
                self.c.POP_TOP()
          for e in ends:
             e()
          if self.c.stack_size is None:
             self.c.stack_size = ps
          if ps != self.c.stack_size:
             raise CompileError('compile error')
       return gen
 

  #ifthen      = THEN ws? stmts ws? (ELSE ws? stmts?)?
  #  ifstmt      = stmt (ws? stmt)?
    def visit_ifstmt(self,node,children):
       #if(c a [else] b): the else keyword is optional here
       return (children[0],children[1][0][2] if children[1] else None)

    def visit_ifthen(self,node,children):
       return (children[2],children[4][0][2][0] if children[4] and children[4][0][2] else None)

    def visit_if(self,node,children):
        #if = IF LPAR ws? assign ws?  (ifthen/ifstmt) ws? RPAR
        def gen_if(ref=False,node=node,children=children):
           #print children[5]
           #exit(0)
           self.gen_cond(node,children[3],children[5][0][0],children[5][0][1])
        return gen_if

    def visit_case_list(self,node,children):
      #LPAR (list / assign) ws? stmts ws? RPAR case_list?
      #a key of t is the default clause
      text = node.children[1].text.strip()
      if text == 't':
         key = 'DEFAULT'
      elif text.startswith('('):
         #a list of keys, e.g. ((a b) ...): data, never evaluated
         data = tuple(runtime.read_datum(text) or ())
         key = lambda data=data: self.c.LOAD_CONST(data)
      else:
         key = children[1][0]
      if not children[6]:
         return ([key],[children[3]])
      v,s = children[6][0]
      v = v + [key]
      s = s + [children[3]]
      return (v,s)

    def visit_case(self,node,children):
      #CASE LPAR ws? assign ws? case_list RPAR
      def gen_case(ref=False,node=node,children=children):
         #the selector can be any expression (e.g. self->x), not only a variable
         children[3]()

         v,s = children[5]
         #case_list collects clauses last-first; test them in source order
         v, s = v[::-1], s[::-1]
         dones = []
         for i in range(len(v)):
            if v[i] == 'DEFAULT':
               #input -> result of the clause body
               self.c.LOAD_CONST(None)
               s[i]()
               self.c.ROT_TWO()
               self.c.POP_TOP()
               dones.append(self.c.JUMP_FORWARD())
               break
            self.c.DUP_TOP()
            #input,input
            v[i]()
            #input,input,case
            self.c.DUP_TOP()
            #input,input,case,case
            self.c.ROT_THREE()
            #input,case,input,case
            self.c.COMPARE_OP("==")
            #input,case,comp
            run = self.c.POP_JUMP_IF_TRUE()
            self.c.DUP_TOP()
            #input,case,case
            self.c.LOAD_GLOBAL("isinstance")
            self.c.ROT_TWO()
            self.c.LOAD_GLOBAL("list")
            self.c.LOAD_GLOBAL("tuple")
            self.c.BUILD_TUPLE(2)
            self.c.CALL_FUNCTION(2)
            #input,case,islist
            norun = self.c.POP_JUMP_IF_FALSE()
            #input,case
            self.c.ROT_TWO()
            #case,input
            self.c.DUP_TOP()
            #case,input,input
            self.c.ROT_THREE()
            #input,case,input
            self.c.ROT_TWO()
            #input,input,case
            self.c.COMPARE_OP("in")
            #input,in
            norun2 = self.c.POP_JUMP_IF_FALSE()
            self.c.LOAD_CONST(None)
            #input,none
            #self.c.JUMP_ABSOLUTE(run)
            
            run()
            self.c.POP_TOP()
            self.c.LOAD_CONST(None)
            s[i]()
            self.c.ROT_TWO()
            self.c.POP_TOP()
            dones.append(self.c.JUMP_FORWARD())
            norun()
            self.c.POP_TOP()
            norun2()

         if 'DEFAULT' not in v:
            #no clause matched: the value is nil, not the selector
            self.c.POP_TOP()
            self.c.LOAD_CONST(None)
         for d in dones:
            d()
      return gen_case

    def visit_exists(self,node,children):
       #EXISTS LPAR identifier ws? ororexpr ws? assign RPAR
       #TODO: redo this to generate a lambda
       def gen_exists(ref=False,node=node,children=children):
          self.push_lambda()
          children[6]()
          lam = self.pop_lambda()

          def pred(node=node,children=children,lam=lam):
             self.c.POP_TOP()
             self.c.LOAD_FAST('#procs')
             self.c.LOAD_CONST(lam)
             self.c.BINARY_SUBSCR()
             self.c.CALL_FUNCTION(0)

          children[4]()
          self.pprint("Range: ")
          self.c.POP_TOP()
          self.gen_loop(children[2]()[1],children[4],pred,rtrue=False)
       return gen_exists

    def visit_forall(self,node,children):
       #FORALL LPAR identifier ws? ororexpr ws? assign RPAR
       #forall(x l p) is !exists(x l !p): t when p holds for every element
       def gen_forall(ref=False,node=node,children=children):
          self.push_lambda()
          children[6]()
          self.coerse()
          self.c.UNARY_NOT()
          lam = self.pop_lambda()

          def pred(node=node,children=children,lam=lam):
             self.c.POP_TOP()
             self.c.LOAD_FAST('#procs')
             self.c.LOAD_CONST(lam)
             self.c.BINARY_SUBSCR()
             self.c.CALL_FUNCTION(0)

          children[4]()
          self.c.POP_TOP()
          self.gen_loop(children[2]()[1],children[4],pred,rtrue=False)
          self.coerse()
          self.c.UNARY_NOT()
       return gen_forall

    def visit_setof(self,node,children):
       #SETOF LPAR identifier ws? ororexpr ws? assign RPAR
       def gen_setof(ref=False,node=node,children=children):
          self.push_lambda()
          children[6]()
          lam = self.pop_lambda()

          self.c.LOAD_GLOBAL('PushVars')
          self.c.LOAD_CONST("##setof")
          self.c.BUILD_LIST(1)
          self.c.CALL_FUNCTION(1)
          self.c.POP_TOP()

          self.c.BUILD_LIST(0)
          self.c.LOAD_FAST('#vars')
          self.c.LOAD_CONST('##setof')
          self.c.STORE_SUBSCR()

          def pred(node=node,children=children,lam=lam):
             self.c.POP_TOP()
             self.c.DUP_TOP()
             self.c.LOAD_FAST('#vars')
             self.c.LOAD_CONST('##setof')
             self.c.BINARY_SUBSCR()
             self.c.POP_TOP()

             self.c.LOAD_FAST('#procs')
             self.c.LOAD_CONST(lam)
             self.c.BINARY_SUBSCR()
             self.c.CALL_FUNCTION(0)
             fwd = self.c.POP_JUMP_IF_FALSE()
             self.c.LOAD_FAST('#vars')
             self.c.LOAD_CONST('##setof')
             self.c.BINARY_SUBSCR()
             #self.c.DUP_TOP()
             self.c.LOAD_ATTR('append')
             self.c.ROT_TWO()
             #self.c.ROT_THREE()
             self.c.CALL_FUNCTION(1)
             self.c.POP_TOP()
  
            #self.c.POP_TOP()
             #self.c.POP_TOP()

             fwd2 = self.c.JUMP_FORWARD()
             fwd() 
             self.c.POP_TOP()
             fwd2()
             self.c.LOAD_CONST(False)    #keep going: setof visits every element

          children[4]()
          self.pprint("Range: ")
          self.c.POP_TOP()
          self.gen_loop(children[2]()[1],children[4],pred,rtrue=False)
          self.c.POP_TOP()

          self.c.LOAD_FAST('#vars')
          self.c.LOAD_CONST('##setof')
          self.c.BINARY_SUBSCR()

       return gen_setof

    def visit_lambda(self,node,children):
       # LAMBDA ws? LPAR (identifier ws?)* RPAR ws? stmt ws? 
       def gen_lambda(ref=False,node=node,children=children):
          self.push_lambda()
          children[6]()
          lam = self.pop_lambda()

          def pred(node=node,children=children,lam=lam):
             self.c.POP_TOP()
             self.c.LOAD_FAST('#procs')
             self.c.LOAD_CONST(lam)
             self.c.BINARY_SUBSCR()
             self.c.CALL_FUNCTION(0)

          #children[4]()
          #self.pprint("Range: ")
          pred()

          v = children[3][0][0]()[1]
          self.c.LOAD_CONST(v)
          #self.gen_loop(children[2]()[1],children[4],pred,rtrue=False)
       return gen_lambda

    def visit_lambda2(self,node,children):
       # LAMBDA LPAR ws? LPAR (identifier ws?)* RPAR ws? stmt ws? RPAR
       def gen_lambda2(ref=False,node=node,children=children):
          self.push_lambda()
          children[7]()
          lam = self.pop_lambda()

          def pred(node=node,children=children,lam=lam):
             self.c.POP_TOP()
             self.c.LOAD_FAST('#procs')
             self.c.LOAD_CONST(lam)
             self.c.BINARY_SUBSCR()
             self.c.CALL_FUNCTION(0)

          #children[4]()
          #self.pprint("Range: ")
          pred()

          v = children[4][0][0]()[1]
          self.c.LOAD_CONST(v)
          #self.gen_loop(children[2]()[1],children[4],pred,rtrue=False)
       return gen_lambda2


    def visit_for(self,node,children):
       # FOR LPAR identifier ws? ororexpr ws? ororexpr ws? stmts RPAR
       def gen_for(ref=False,node=node,children=children):
          def range_compute(node=node,children=children):
              self.c.LOAD_GLOBAL('range')
              self.c.LOAD_GLOBAL('int')
              children[4]() #get initial value
              self.c.CALL_FUNCTION(1)
              self.c.LOAD_GLOBAL('int')
              children[6]() #get end value
              self.c.CALL_FUNCTION(1)
              self.c.LOAD_CONST(1)
              self.c.BINARY_ADD()
              self.c.CALL_FUNCTION(2)

          def loop(node=node,children=children):
              children[8]()
              self.c.POP_TOP()
              self.c.LOAD_CONST(False)
             
          self.gen_loop(children[2]()[1],range_compute,loop)
       return gen_for

    def do_exit(self):
        self.c.LOAD_GLOBAL('exit')
        self.c.LOAD_CONST(0)
        self.c.CALL_FUNCTION(1)
        self.c.POP_TOP()

    def gen_loop(self,var,iter_obj,stmts,rtrue=True):
        print("before for ss: " + str(self.c.stack_size))
        self.c.LOAD_GLOBAL('PushVars')
        self.c.LOAD_CONST(var)
        self.c.BUILD_LIST(1)
        self.c.CALL_FUNCTION(1)
        self.c.POP_TOP()


        iter_obj() #get initial value
        #self.pprint("Init: ")        
        self.c.LOAD_GLOBAL('_seq')       #nil iterates as the empty list
        self.c.ROT_TWO()
        self.c.CALL_FUNCTION(1)

        self.c.GET_ITER()
        #self.pprint("IterObj: ")        

        loop = self.c.curPos()

        fwd = self.c.FOR_ITER()
        #self.pprint("Iter: ")        

        self.c.DUP_TOP()
        self.c.LOAD_FAST("#vars")
        self.c.LOAD_CONST(var)
        self.c.STORE_SUBSCR()
        self.c.LOAD_CONST(None)
        #do statements

        stmts() 
        self.coerse()
        fwd2 = self.c.POP_JUMP_IF_TRUE()
        self.c.POP_TOP()
        self.c.JUMP_ABSOLUTE(loop)
        fwd2()
        self.pprint("on exit1")

        self.c.ROT_TWO()
        self.pprint("on exit2")
        self.c.POP_TOP()
        fwd2 = self.c.JUMP_FORWARD()
        fwd()
        self.c.LOAD_CONST(False)
        fwd2()

        #self.pprint("on exit2")

        self.c.LOAD_GLOBAL('PopVars')
        self.c.LOAD_CONST(var)
        self.c.BUILD_LIST(1)
        self.c.CALL_FUNCTION(1)
        self.c.POP_TOP()    
        #self.pprint("on exit3")

#        if rtrue:
#           self.c.POP_TOP()    
#           self.c.LOAD_CONST(True) #for always returns true

        self.pprint("on exit4")

    def visit_foreach(self,node,children):
       # FOREACH LPAR identifier ws? ororexpr ws? stmts RPAR
       def gen_foreach(ref=False,node=node,children=children):
          def loop(node=node,children=children):
             children[6]()
             self.c.POP_TOP()
             self.c.LOAD_CONST(False)
          self.gen_loop(children[2]()[1],children[4],loop)
       return gen_foreach

    def visit_assign(self,node,children):
#       assign     = tuple (EQU assign)?
        def gen_assign(ref=False,node=node,children=children):
            if children[1]:
               #print "As: " + str(self.c.stack_size) 
               children[1][0][1]()  
               #stack: rhs
               self.c.DUP_TOP()
               #stack: rhs,rhs
               t = children[0](ref="assign")
               if t == "sqg":
                  self.c.LOAD_GLOBAL("setsqg")
                  self.c.ROT_THREE()
                  self.c.CALL_FUNCTION(2)
                  self.c.POP_TOP()
               else:
                  #stack: rhs,rhs,obj,label: _setitem(rhs, obj, label)
                  self.c.LOAD_GLOBAL('_setitem')
                  self.c.ROT_FOUR()
                  self.c.CALL_FUNCTION(3)
                  self.c.POP_TOP()
                  #print "Bs: " + str(self.c.stack_size) 
               #exit(0)
            else:
               return children[0](ref=ref)
        return gen_assign

    def visit_stmt(self,node,children):
        def gen_stmt(node=node,children=children):
            self.c.POP_TOP()
            return children[0]()
        return gen_stmt

    def visit_stmts(self,node,children):
        def gen_stmts(node=node,children=children):
           try:
              children[0]()
           except AssertionError as e:
              print(str(e))
              print(traceback.format_exc(limit=5))
              print(node.text)
              print("possible dead code")
           if children[2]:
              children[2][0]()
        return gen_stmts

    def pprint(self,t):
       self.c.LOAD_CONST(t)
       self.c.PRINT_EXPR()
     
       self.c.DUP_TOP()
       self.c.PRINT_EXPR()
       self.c.LOAD_CONST("\n")
       self.c.PRINT_EXPR()

    def bind_params(self, required, spec, body_text=''):
       ##bound = bindArgs(args, kwargs, required, optional, key, rest)
       opt = tuple(n for k, n, g in spec if k == '@optional')
       key = tuple(n for k, n, g in spec if k == '@key')
       rest = [n for k, n, g in spec if k == '@rest']
       self.c.LOAD_GLOBAL('bindArgs')
       self.c.LOAD_FAST('#args')
       self.c.LOAD_FAST('#kwargs')
       self.c.LOAD_CONST(tuple(required))
       self.c.LOAD_CONST(opt)
       self.c.LOAD_CONST(key)
       self.c.LOAD_CONST(rest[0] if rest else None)
       self.c.CALL_FUNCTION(6)
       self.c.STORE_FAST('#bound')

       def store(name):
          self.c.LOAD_FAST('#vars')
          self.c.LOAD_CONST(name)
          self.c.STORE_SUBSCR()

       #in order, so defaults can refer to earlier parameters
       for kind, name, gen in [('', n, None) for n in required] + list(spec):
          if gen is None or kind in ('@rest', '@aux'):
             self.c.LOAD_FAST('#bound')
             self.c.LOAD_ATTR('get')
             self.c.LOAD_CONST(name)
             if kind in ('', '@rest', '@aux') or ("boundp('%s)" % name) not in body_text:
                self.c.CALL_FUNCTION(1)
             else:
                #an @optional/@key parameter the body tests with boundp (a
                #default given in the body): unbound until supplied or set
                self.c.LOAD_CONST('unbound')
                self.c.CALL_FUNCTION(2)
             store(name)
             continue
          #value if supplied, else the default (evaluated now)
          self.c.LOAD_CONST(name)
          self.c.LOAD_FAST('#bound')
          self.c.COMPARE_OP("in")
          has = self.c.POP_JUMP_IF_TRUE()
          gen()
          store(name)
          done = self.c.JUMP_FORWARD()
          has()
          self.c.LOAD_FAST('#bound')
          self.c.LOAD_CONST(name)
          self.c.BINARY_SUBSCR()
          store(name)
          done()

    def prolog(self):
       self.c.LOAD_GLOBAL('skill')
       self.c.LOAD_ATTR('procedures')
       self.c.STORE_FAST('#procs')

       self.c.LOAD_GLOBAL('skill')
       self.c.LOAD_ATTR('variables')
       self.c.STORE_FAST('#vars')

    def push_lambda(self):
       global lambda_count
       self.c = Code()
       self.code_stack.append(self.c)

       self.c.co_argcount = 0
       self.c.co_varnames = []
       self.c.co_firstlineno = 1
       #not a decompiler label, and unique across files compiled in other runs
       self.c.co_name = "pill_lambda_%s_%d" % (os.path.basename(getattr(self, 'filename', '') or '').split('.')[0], lambda_count)
       lambda_count += 1

       self.prolog()
       self.c.LOAD_CONST(None) #Nil is default return value

    def pop_lambda(self):
       self.c.RETURN_VALUE()
       name = self.c.co_name
       f = types.FunctionType(self.c.code(),globals())
       dis(self.c.code())
       #exit(0);
       self.code_stack = self.code_stack[:-1]
       self.c = self.code_stack[-1]
       skill.procedures[name] = f
       skill.iprocs[name] = f.__code__

       return name

    #Parameter specs (@optional/@key/@rest/@aux): visitors return
    #(kind, name, default generator or None) triples
    def visit_param_kw(self,node,children):
       return node.text.strip().lstrip('\\')

    def visit_param_default(self,node,children):
       #LPAR ws? (identifier/NIL) ws? (assign ws?)? RPAR
       name = node.children[2].text.strip()
       gen = children[4][0][0] if children[4] else None
       return (name, gen)

    def visit_param_item(self,node,children):
       c = children[0]
       if isinstance(c, tuple):
          return c
       return (c()[1], None)

    def visit_param_spec(self,node,children):
       #(param_kw ws? (param_item ws?)*)+
       spec = []
       for group in children:
          kind = group[0]
          for item in group[2] or []:
             name, gen = item[0]
             spec.append((kind, name, gen))
       return spec

    def visit_old_optional(self,node,children):
       return []

    def visit_procedure(self,node,children): 
        # PROCEDURE LPAR ws? identifier LPAR ws? (identifier ws?)* RPAR ws? stmts RPAR
        # PROCEDURE LPAR ws? identifier LPAR ws? (identifier ws?)* string? ws? (OPTIONAL ws? (identifier ws?)*)? RPAR ws? stmts RPAR
        # PROCEDURE ws? LPAR ws? identifier ws? LPAR ws? (identifier ws?)* string? ws? (OPTIONAL ws? LPAR ((identifier/NIL) ws? RPAR)*)? RPAR ws? stmts RPAR

        def gen_procedure():
           self.c = Code()
           self.code_stack.append(self.c)

           self.c.co_argcount = 0
           self.c.co_varnames = []
           self.c.co_firstlineno = 1
           self.c.co_filename = self.filename;

           proc = children[4]()[1]
           if proc == "pcGenCell":
              proc = proc + "_" + self.filename.split(".")[0].replace("/","_") 
           #print proc
           self.c.co_name = proc

           self.locals.append([])
           if not hasattr(self, 'scope_base'):
              self.scope_base = []
           self.scope_base.append(len(self.locals)-1)

           required = [e[0]()[1] for e in children[8] or []]   #None when there are no parameters
           #(param_spec/old_optional)? arrives wrapped in lists: unwrap to the triples
           spec = children[11] or []
           while isinstance(spec, list) and len(spec) == 1 and isinstance(spec[0], list):
              spec = spec[0]
           if not (isinstance(spec, list) and all(isinstance(x, tuple) and len(x) == 3 for x in spec)):
              spec = []

           if not spec:
              for name in required:
                 self.locals[-1].append(name)
                 self.c.co_argcount += 1
                 self.c.co_varnames.append(name)
           else:
              #@optional/@key/@rest: take (*args, **kwargs) and bind below
              self.c.co_varnames += ['#args', '#kwargs']
              self.c.co_flags |= CO_VARARGS | CO_VARKEYWORDS
              self.locals[-1] += required + [n for k, n, g in spec]

           self.prolog()

           #init and push var
           self.c.LOAD_GLOBAL("PushVars")
           for e in self.locals[-1]:
              self.c.LOAD_CONST(e)
           self.c.BUILD_LIST(len(self.locals[-1]))
           self.c.CALL_FUNCTION(1)
           self.c.POP_TOP()
        
           if not spec:
              #load arguments
              for e in self.locals[-1]:              
                 self.c.LOAD_FAST(e)
                 self.c.LOAD_FAST("#vars")
                 self.c.LOAD_CONST(e)
                 self.c.STORE_SUBSCR()
           else:
              self.bind_params(required, spec, node.text)


           self.c.LOAD_CONST(None) #Nil is default return value
           children[14]()
 
           #self.pprint("prepop: ")

           for r in self.returns:
              r()

           #restore var
           self.c.LOAD_GLOBAL("PopVars")
           for e in self.locals[-1]:
              self.c.LOAD_CONST(e)
           self.c.BUILD_LIST(len(self.locals[-1]))
           self.c.CALL_FUNCTION(1,0)
           self.c.POP_TOP()

           self.locals = self.locals[:-1]  
           self.scope_base.pop()
 
           #print "ssr: " + str(self.c.stack_size)

           self.c.RETURN_VALUE()

           has_prog = getattr(self.c, 'has_prog', False)
           f = types.FunctionType(self.c.code(),globals())
           skill.procedures[proc] = _catch_return(f) if has_prog else f
           skill.iprocs[proc] = f.__code__
           if has_prog:
              skill.prog_procs.add(proc)
           self.code_stack = self.code_stack[:-1]
           self.c = self.code_stack[-1]
           self.c.LOAD_CONST(True)
        return gen_procedure

    def visit_block(self,node,children):
        self.c.LOAD_CONST(None)
        self.prolog()
        if children[1]:
           children[1]()
        self.c.RETURN_VALUE()

    def visit_ws(self,node,visited_children):
        return None
     
    def generic_visit(self, node, visited_children):
        #try:
        #   print node.expr_name
        #except:
        #   pass
        if node and "".join(node.text.split()) == "":
           return None
        return visited_children or node

#iv = Visitor("")
#g =  grammar.parse(open("out.il","r").read())

c = """
procedure( fibonacci(n "d")
 d = n
 if(( n == 1 || n == 2) then
return(1)
else return(fibonacci(n-1) + fibonacci(n-2))
) ;this is a comment
)
"""

skill = types.ModuleType("skill")
skill.procedures = {}
skill.iprocs = {}
class _Globals(dict):
   """SKILL global variables. SKILL++ has one namespace: an unbound name
   reads as its function slot. A saved context keeps each class it defines
   as a record in the class name's function slot, so such a name reads as
   the class; a class without one (its name never bound) reads as nil."""
   def __missing__(self, name):
      import skillpp
      if name in skillpp.classes:
         return skillpp.classes[name] if name in skill.procedures else None
      f = skill.procedures.get(name)
      if f is not None:
         return f
      raise KeyError(name)

skill.variables = _Globals()
skill.varstack = {}
skill.prog_procs = set()      #procedures with a prog (they catch non-local returns)

#Code and evalstring() require different handling of parenthesis, fun
grammar = Grammar(grammar)

def update_grammar():
   grammar['func_name'].members = [Literal(x) for x in sorted(skill.procedures.keys(),key=lambda x: -len(x))]

def run(s,filename="eval",code=False):
   global iv
   breaks = []
   for m in re.finditer(r'\n', s):
         breaks.append(m.start())

   update_grammar()
   if code:
      g =  grammar.parse(s)#e)
      iv = Visitor(breaks,True,filename)
   else:
      g =  grammar.parse(s)#e)
      iv = Visitor(breaks,False,filename)

   o = iv.visit(g)
   #Check if there are statements to perform
   r = types.FunctionType(iv.c.code(),globals())()
   #print(r)
   #exit(0)

   return r

def load(f):
   return run(open(f,"r").read().split("#####")[0],f,True) 


def bindArgs(args, kwargs, required, optional, key, rest):
   """Values supplied for a SKILL procedure's parameters: {name: value}.
   Parameters not supplied are absent (so their defaults apply), except
   required ones (nil) and @rest (the remaining positional arguments)."""
   out = {}
   for i, n in enumerate(required):
      out[n] = args[i] if i < len(args) else None
   i = len(required)
   for n in optional:
      if i < len(args):
         out[n] = args[i]
      i += 1
   for n in key:
      if n in kwargs:
         out[n] = kwargs[n]
   if rest:
      out[rest] = list(args[i:])
   return out

_VARLOG = []          #names pushed by PushVars, innermost last

class _NonLocalReturn(Exception):
   def __init__(self, value):
      self.value = value

def _nonlocal_return(value):
   raise _NonLocalReturn(value)

def _catch_return(f):
   """A function with a prog: a return from inside a closure it calls exits
   here with the value, after undoing the bindings left pushed."""
   def call(*args, **kwargs):
      mark = len(_VARLOG)
      try:
         return f(*args, **kwargs)
      except _NonLocalReturn as e:
         while len(_VARLOG) > mark:
            v = _VARLOG.pop()
            if skill.varstack.get(v):
               skill.variables[v] = skill.varstack[v][-1]
               skill.varstack[v] = skill.varstack[v][:-1]
         return e.value
   call.__name__ = f.__name__
   call.__wrapped__ = f
   return call

def PushVars(l):
   _VARLOG.extend(l)
   for e in l:
     if e not in skill.varstack:
       skill.varstack[e] = []
     if e in skill.variables:
       skill.varstack[e].append(skill.variables[e])
     else:
       skill.varstack[e].append(None)
     skill.variables[e] = None

def PopVars(l):
   if l:
      del _VARLOG[-len(l):]
   for e in l:
      skill.variables[e] = skill.varstack[e][-1]
      skill.varstack[e] = skill.varstack[e][:-1]

def unpickle_code(ms):
    co = marshal.loads(ms)
    assert isinstance(co, types.CodeType)
    return co

def pickle_code(co):
    assert isinstance(co, types.CodeType)
    ms = marshal.dumps(co)
    return unpickle_code, (ms,)

copyreg.pickle(types.CodeType, pickle_code, unpickle_code)

import runtime as runtime

def genShapeData(foo):
   print("genShapeData!")
   return context.shapes

cell_lib = {}
def layout(cell,extra_params=None):
   if not cell in cell_defs:
      return 
   context.push()
   loadcell(cell)
   global pcell_updates
   for name,value in pcell_updates:
      context.bag[name] = props.StringProperty(name,value)
      run(context.props['cbs'][name],"props","unknown")
   pcell_updates = []

   #Must be called after pcell updates
   apply_params()

   if extra_params:
      assert(isinstance(extra_params,list))
      for t in extra_params:
         p = props.Property(t[0],t[2],t[1])
         context.params[t[0]] = p
         context.bag[t[0]] = p
         context.params['parameters'][t[0]] = p

   print("inst params: " + str(context.params))

   p = json.dumps(context.params)
   h = hashlib.md5(p.encode('UTF-8')).hexdigest()
   cell_name = current_cell['cell_name'] + "@" + h[:10]
   
   if cell_name in cell_lib:
     context.pop()
     return cell_lib[cell_name]
   runtime.push_cell(cell_name)

#   print skill.procedures[current_cell['func']]({'parameters' : context.params, 'lib' : {'name' : skill.variables['cdfgData']['id']['lib']['name']} , 'cell' : {'name' : skill.variables['cdfgData']['id']['cell']['name']}} )
   #print(context.params)
   #exit(0)
   print(skill.procedures[current_cell['func']]({'parameters' : context.params, 
                 'lib' : props.Property('lib','foo','string'),
                 'cell' : props.Property('cell','bar','string'),
                 'shapes' : tools.Lazy(None,genShapeData)} ))

   context.pop()
   cell_lib[cell_name] = runtime.pop_cell()
   return cell_lib[cell_name]

def getprops(cell):
   print(cell)
   print(cell_defs.keys())

   if not cell in cell_defs:
      return 

   context.push()
   loadcell(cell)
   props = context.params
   context.pop()
   return props

def init(layermap):
   runtime.run(layermap,skill,run,layout,getprops)

def load_tech(path):
   """Install tech file functions (techGetSpacingRule, techGetLayerNum, ...)
   backed by an OpenAccess tech.db. Call after init(), which installs stubs."""
   from oadb import skill as techskill
   tf = techskill.register(skill.procedures, path)
   #use the tech file's database unit as the layout grid
   runtime.set_dbu(1.0 / tf.dbu)
   return tf

def _truth(x):
   #SKILL truth for conditions: nil, false and '() are false, anything else
   #(0 and "" included) is true
   if x is None or x is False:
      return False
   if isinstance(x, (list, tuple)) and not x:
      return False
   if isinstance(x, BooleanProperty):
      return x['value']
   return True

def _sdiv(a, b):
   """SKILL a / b: integers divide to an integer (truncated toward zero)."""
   if type(a) is int and type(b) is int:
      q = abs(a) // abs(b)
      return q if (a >= 0) == (b >= 0) else -q
   return a / b

class _NilTable(dict):
   """A table made with makeTable(name nil): missing keys read as nil."""
   def __missing__(self, key):
      return None

def _setitem(value, obj, key):
   """obj->key = value / obj[key] = value; on a disembodied property list
   (nil name value ...) the name's value is replaced or added."""
   if isinstance(obj, list) and isinstance(key, str) and (not obj or obj[0] is None):
      for i in range(1, len(obj) - 1, 2):
         if obj[i] == key:
            obj[i + 1] = value
            return value
      if not obj:
         obj.append(None)
      obj.extend([key, value])
      return value
   obj[key] = value
   return value

def _seq(x):
   return () if x is None else x

def _getprop(pair):
   #SKILL obj->name (getq): nil for a nil object or a missing property
   obj, name = pair
   if obj is None:
      return None
   try:
      return obj[name]
   except (KeyError, IndexError, TypeError):
      if isinstance(obj, (list, tuple)) and isinstance(name, str):
         #a disembodied property list (nil name value ...)
         for i in range(1, len(obj) - 1, 2):
            if obj[i] == name:
               return obj[i + 1]
      return None

class CompileError(Exception):
   pass

# bump when code generation changes: .ilc caches of another version are rebuilt
COMPILER_VERSION = 14  # 6: ~> assigns; 7: loops over nil, forall; 8: cond values; 9: setof; 10: integer /; 11: lambda names; 12: stores via _setitem; 13: non-local return; 14: (a->b)->c

def missing(name):
   """A placeholder for a function defined nowhere: raises when called."""
   def f(*args, **kwargs):
      raise NotImplementedError('SKILL function not available: %s' % name)
   f.__name__ = name
   f._missing = True
   return f

def run_init_procs(names):
   """Call a context's init procedures; [(name, error)] for those that fail."""
   errors = []
   for name in names:
      f = skill.procedures.get(name)
      if f is None or getattr(f, '_missing', False):
         continue
      try:
         f()
      except Exception as e:
         errors.append((name, '%s: %s' % (type(e).__name__, e)))
   return errors

def load_context(heap_dump, il_files, version=COMPILER_VERSION):
   """Load a decompiled SKILL++ context: classes and method tables from a
   ctxheap.py dump, function bodies from daenerys .il files (named
   label@index.il). Functions called but defined nowhere get placeholders
   that raise when called, naming the missing function."""
   import os, skillpp
   labels = {os.path.basename(f).split('@')[0]: f for f in il_files}
   by_addr = {os.path.basename(f).split('@')[1].split('.')[0]: os.path.basename(f).split('@')[0]
              for f in il_files}
   skillpp.load_heap_dump(heap_dump, runtime.read_datum, by_addr)

   called = set()
   for f in il_files:
      called |= set(re.findall(r'(?<![\w\\])([A-Za-z_][A-Za-z_0-9?]*)\(', open(f).read()))
   keywords = {'if', 'when', 'unless', 'case', 'cond', 'foreach', 'for', 'while', 'prog', 'let',
               'return', 'setof', 'exists', 'lambda', 'list', 'procedure', 'forall', 'function'}


   for name in (called | set(labels) | set(skillpp.generics)) - keywords:
      if name not in skill.procedures:
         skill.procedures[name] = missing(name)
   for f in skillpp.FUNCTIONS:
      skill.procedures[f.__name__] = f

   #a function this context defines only replaces one already present (a
   #builtin, or another context's) when the heap names it a global
   #function (putd); daenerys can mislabel an anonymous function after a
   #symbol in its header
   globals_ = set(re.findall(r"^putd\('([^ ]+) ", open(heap_dump).read(), re.M))
   before = {k: v for k, v in skill.procedures.items()
             if not getattr(v, '_missing', False)}

   n = 0
   failed = load_context.failed = []
   for label, f in sorted(labels.items()):
      if label in skillpp.generics:
         continue                 # generic function stubs: the dispatcher replaces them
      try:
         cload(f, version)
         n += 1
      except Exception as e:
         failed.append((f, '%s: %s' % (type(e).__name__, e)))
   for k, v in before.items():
      if k not in globals_ and skill.procedures.get(k) is not v:
         skill.procedures[k] = v
   for k, v in skillpp.defines.items():     #the runtime's own bindings win
      if k not in skill.variables:
         skill.variables[k] = _NilTable() if v == '#<table>' else v
   skillpp.install(skill.procedures, skill.variables)
   #the context's init procedures (Virtuoso's callInitProc): run by the
   #caller once the host runtime's functions are installed
   m = re.search(r'^_initProcs = \((.*)\)\s*$', open(heap_dump).read(), re.M)
   load_context.init_procs = re.findall(r'(?<!")\b([A-Za-z_][\w?]*)\b(?!")', m.group(1)) if m else []
   return n

def cload(code,version):
   compiled = code.split(".")[0] + ".ilc"
   h = hashlib.md5(open(code).read().encode('UTF-8')).hexdigest()
   try:
      p = pickle.load( open( compiled, "rb" ))
      assert(p['version'] == version)
      assert(p['code'] == code)
      assert(p['hash'] == h)
      #interp.skill.iprocs = p['functions']
      progs = p.get('progs', ())
      for k,v in p['functions'].items():
          f = types.FunctionType(v,globals())
          skill.procedures[k] = _catch_return(f) if k in progs else f
          if k in progs:
             skill.prog_procs.add(k)
   except Exception as e:
      print(e)
      print("Compiling: " + code)
      skill.iprocs = {} #clear already loaded functions
      load(code)
      p = { 'version' : version, 'code' : code, 'hash' : h, 'functions' : skill.iprocs,
            'progs' : [k for k in skill.iprocs if k in skill.prog_procs]}
      pickle.dump( p, open( compiled, "wb" ) )


def load_defaults(defaults):
   print("LOADING DEFAULTS")
   defaults = props.load_defaults("(" + defaults + ")")
   for e in defaults:
      if len(e) < 3:
         continue
      v = None
      print("V1: " + e[0])
      print(e)
      if e[1] == "string":
         context.params[e[0]] = e[2]
      elif e[1] == "boolean":
         context.params[e[0]] = 'TRUE' if e[2] == "t" else 'FALSE'
      elif e[1] == "float":
         context.params[e[0]] = float(e[2])
      elif e[1] == "int":
         context.params[e[0]] = int(e[2])
      elif e[1] == "list":
         context.params[e[0]] = e[2]
         print(e[0])
         print(context.params[e[0]])

def load_props(props):
   runtime.load_props(props)

def apply_params():
   for k,v in context.bag.items():
      if isinstance(v,props.StringProperty) or isinstance(v,props.BooleanProperty) or isinstance(v,props.FloatProperty) or isinstance(v,props.IntProperty) or isinstance(v,props.ListProperty):
         if 'value' in v:
            context.params[k] = props.Property(k,v['value'],v['valueType'])

def cdfg_init(library,cell_name):
   skill.variables['cdfgData'] = context.bag
   skill.variables['cdfgData']['id'] = {'lib' : {'name' : library} , 'cell' : {'name' : cell_name}, 'libName' : library, 'cellName' : cell_name, 'name' : cell_name}
   skill.variables['cdfgData']['recall'] = {'value' : '0'}

def loadcell(cell):
   global current_cell
   #load defaults into interpreter
   print("cd: " + str(cell_defs.keys()))
   current_cell = cell_defs[cell]
   context.params = {}
   load_defaults(current_cell['defaults'])


   if "props" in current_cell:
      load_props(current_cell['props'])
   else:
     context.bag = props.PropertyDict()
     context.bag.update(context.params)
  
   context.params = context.bag
   context.params['parameters'] = {}
   context.params['parameters'].update(context.params)
   del context.params['parameters']["parameters"]

   #This initializes the pcell callback stuff
   cdfg_init(current_cell['library'],current_cell['cell_name'])

cell_defs = {}
def load_cells(cells):
   for cell in cells:
      cell_defs[cell['cell_name']] = cell

pcell_updates = []
def pcell_apply(name,value):
   global pcell_updates
   pcell_updates.append((name,value))


