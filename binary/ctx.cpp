//Copyright (C) 2019 Jon Pry
//
//This file is part of Pill.
//
//Pill is free software: you can redistribute it and/or modify
//it under the terms of the GNU General Public License as published by
//the Free Software Foundation, either version 2 of the License, or
//(at your option) any later version.
//
//Pill is distributed in the hope that it will be useful,
//but WITHOUT ANY WARRANTY; without even the implied warranty of
//MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
//GNU General Public License for more details.
//
//You should have received a copy of the GNU General Public License
//along with Pill.  If not, see <http://www.gnu.org/licenses/>.

#include "main.h"
#include <stdexcept>
#include <sys/wait.h>

//Decoder consistency checks: throw so one bad function doesn't stop the dump
struct DecodeError : std::runtime_error { using std::runtime_error::runtime_error; };
#define CHECK_STR2(x) #x
#define CHECK_STR(x) CHECK_STR2(x)
#define CHECK(c) do { if(!(c)) throw DecodeError(__FILE__ ":" CHECK_STR(__LINE__) ": " #c); } while(0)
#include "args.hxx"

//TODO: there are 2 versions of the header with some kind of offset difference. 
//This code only handles one version of it

#define PAGE(x) (x & ~0xFFFul)
#define OFS(x)  (x & 0xFFFul)

enum {FUN_TYPE=1,LIST_TYPE,FIX_TYPE,SYM_TYPE=5,FLO_TYPE=8,STR_TYPE};

map<uint64_t,uint64_t> pgmap;
map<uint64_t,uint16_t> typmap;
uint64_t orig_strtab, strtab, arytab;
uint8_t *buf;
fs::path output_dir;
set<uint64_t> consumed;
map<uint64_t,SList*> frompos;

//SKILL++ (Scheme mode) support. Closures and methods carry no name word: a
//function's code starts with its argument symbols. Variables are addressed
//by frame depth and 1-based index (RefSLocalVar idx, RefSLexVar depth idx),
//where frames follow the closure nesting (LoadFunction/MakeClosure).
bool g_nameless = false;                  //functions have no name word
map<uint64_t,uint64_t> cell_to_start;     //function cell address -> code word index
map<uint64_t,vector<string>> func_args;   //code word index -> argument names
map<uint64_t,uint64_t> func_parent;       //code word index -> enclosing function's
map<uint64_t,string> func_names;
set<uint64_t> g_shifted;                   //functions whose header starts one word late          //code word index -> name (--names file)
map<uint64_t,uint64_t> func_body;         //code word index -> word index where code starts
map<uint64_t,vector<string>> func_proto;  //code word index -> parameter list as printed
uint64_t cur_func = 0;                    //code word index of the function being decoded
int pending_default = -1;                 //slot tested by the defaults prologue's unbound check

string var_name(uint32_t depth, uint32_t idx){
   //functions without parameters get no frame of their own: their variable
   //references address the enclosing function's frame
   uint64_t f = cur_func;
   auto up = [&](){
      auto it = func_parent.find(f);
      if(it == func_parent.end()) return false;
      f = it->second;
      return true;
   };
   while(func_args[f].empty())
      if(!up()) return "var_" + to_string(depth) + "_" + to_string(idx);
   for(uint32_t d=0; d < depth; d++){
      if(!up())
         return "lexvar_" + to_string(depth) + "_" + to_string(idx);
      while(func_args[f].empty())
         if(!up()) return "lexvar_" + to_string(depth) + "_" + to_string(idx);
   }
   auto &a = func_args[f];
   if(idx >= 1 && idx <= a.size())
      return a[idx-1];
   return "var_" + to_string(depth) + "_" + to_string(idx);
}

//prefix for anonymous functions' labels, so labels from several contexts
//loaded together don't collide (-p)
string g_lambda_prefix;

string func_label(uint64_t start, int depth=0){
   auto it = func_names.find(start);
   if(it != func_names.end())
      return it->second;
   auto p = func_parent.find(start);
   if(p != func_parent.end() && depth < 32)
      return func_label(p->second, depth+1) + "__lambda_" + to_hex(start);
   return g_lambda_prefix + "lambda_" + to_hex(start);
}

//a number or string literal (a body that is only its value, e.g. a constant)
bool is_literal_atom(const string &a){
   if(a.empty()) return false;
   if(a[0] == '"') return true;
   char *end = nullptr;
   strtod(a.c_str(), &end);
   return end && *end == 0;
}

//an @optional/@key parameter of the function being decoded
bool is_optional_param(const string &v){
   auto it = func_proto.find(cur_func);
   if(it == func_proto.end()) return false;
   bool opt = false;
   for(auto &p : it->second){
      if(p == "@optional" || p == "@key"){ opt = true; continue; }
      if(p == "@rest" || p == "@aux"){ opt = false; continue; }
      if(!opt) continue;
      string name = p;
      if(name.size() > 2 && name[0] == '(')
         name = name.substr(1, name.find(' ') == string::npos ? name.size()-2 : name.find(' ')-1);
      if(name == v) return true;
   }
   return false;
}

const char *codeNames[] = {"Inline Literal", "FuncCall", "KCompile", "SCompile",  
                           "GetProp", "PutProp", "Pop", "Push", 
                           "DefGlobalFun", "DefSGlobalVar", "DefSLocalVar", "SetSLocalVar", 
                           "SetSLexVar", "SetSGlobalVar", "SetKLocalVar", "SetKGlobalVar", 
                           
                           "ForBegin", "ForCheck", "ForeachBegin", "ForeachCheck", //ForBegin = 16
                           "Forallbegin", "ForallCheck", "ExistsBegin", "ExistsCheck", 
                           "SetofBegin", "SetofCheck", "TailReturn", "DebugBreak", 
                           "NativeCall", "VerifyFun", "KDefaultsEnd", "SDefaultsEnd", 

                           "CodeBegin", "CodeEnd", "FuncEnd", "FuncReturn", //Codebegin = 32
                           "FormEnd", "EndReturn", "AssignOp", "EndDebug",
                           "DebugFormEnd", "ProgBegin", "ProgEnd", "TailProgEnd", 
                           "KLetEnd", "ProgLabel", "litblock", "BranchIfNotZeroAndLoadZero", 

                           "BranchIfZero", "BranchIfNotZero", "BranchForward", "BranchBackward", //BEZ = 48
                           "BranchIfBound", "BranchIfZeroLoad1", "BNEQ", "BNEQ2", 
                           "BNEQI", "BNEQI2", "Branch NOT IN", "Branch NOT IN2", 
                           "ProgGo", "Break", "CondImply", "DebugExit", 

                           "LoadNil", "LoadT", "LoadLiteral", "InlineInt", 
                           "RefKLocalVar", "RefKGlobalVar", "RefKLocalFunc", "RefSLocalVar", 
                           "RefSLexVar", "RefSGlobalVar", "RefSGlobalFunc", "LRefGlobalVar", 
                           "LRefLexVar", "LoadFunction", "MakeClosure", "Reserved",
 
                           "Call", "TailCall", "NCall", "TailNCall", 
                           "ICall", "TailICall", "Environment", "KLetBegin", 
                           "ArgsOriginal", "ArgsUnbound", "PCall", "TailPCall", 
                           "DebugEnter", "DebugBegin", "DebugAtomic", "TCovHitCount", 

                           "" };

uint8_t codeTypes[] = {0x11, 0xf, 0x13, 0x13, 
                      0x20, 0x9, 0x11, 0x11, 
                      0x20, 0xd, 0x21, 0x21, 
                      0x21, 0x20, 0x20, 0x20, 

                      0x22, 0x22, 0x22, 0x22, 
                      0x22, 0x22, 0x22, 0x22, 
                      0x22, 0x22, 0x11, 0x19, 
                      0x1b, 0x22, 0x16, 0x16, 

                      0x14, 0x15, 0x15, 0x11, 
                      0x12, 0x12, 0x7, 0x12,
                      0x18, 0x23, 0xb, 0xb, 
                      0xb, 0x22, 0x23, 0x22, 

                      0x22, 0x22, 0x22, 0x22, 
                      0x22, 0x22, 0x22, 0x22, 
                      0x22, 0x22, 0x22, 0x22, 
                      0x1, 0x6, 0x11, 0x15, 
 
                      0x1a, 0x1a, 0x3, 0x6, 
                      0x1d, 0x1d, 0x1d, 0x1e, 
                      0x1e, 0x1d, 0x1d, 0x1d, 
                      0x1e, 0x1f, 0x1f, 0x11, 

                      0xf, 0xf, 0xa, 0xa, 
                      0x2, 0xf, 0x6, 0xd, 
                      0x0, 0x0, 0x10, 0x10, 
                      0x11, 0x17, 0x11, 0x1c, 

                      0x1a, 0x1a, 0x3, 0x6, 
                      0x1d, 0x1d, 0x1d, 0x1e, 
                      0x1e, 0x1d, 0x1d, 0x1d, 
                      0x1e, 0x1f, 0x1f, 0x11, 

                      0xf, 0xf, 0xa, 0xa, 
                      0xf, 0xf, 0x6, 0xd, 
                      0x0, 0x0, 0x10, 0x10, 
                      0x11, 0x17, 0x11, 0x1c};

const char* atoms[]= {"dummy", "dummy" , "dummy" , "call" , 
                     "call" , "call" , "call" , "call" , 
                     "call" , "dummy" , "if" , "then" , 
                     "else" , "while" , "when" , "unless" , 

                     "case" , "caseq" , "decode" , "cond" , 
                     "and" , "or" , "for" , "foreach" , 
                     "forall" , "setof" , "exists" , "prog1" , 
                     "prog2" , "progn" , "prog" , "go" , 

                     "setq" , "quote" , "defun" , "defvar" , 
                     "def" , "lambda" , "nlambda" , "macro" , 
                     "procedure" , "nprocedure" , "mprocedure" , "eval" , 
                     "getq" , "getqq" , "putpropq" , "putpropqq" , 

                     "predecrement" , "preincrement" , "postdecrement" , "postincrement" , 
                     "setqbitfield1" , "setqbitfield" , "declare" , "dummy" , 
                     "dummy" , "dummy" , "defprop" , "getsgq" , 
                     "setsgq" , "sstatus" , "pp" , "fscanf" , 

                     "scanf" , "sprintf" , "toplevelset" , "errset" , 
                     "dummy" , "dummy" , "define" , "body" , 
                     "local" , "recargs" , "seqargs" , "begin" , 
                     "letseq" , "letrec" , "let" , "dummy" , 

                     "do" , "dummy" , "dummy" , "imply" , 
                     "theenvironment" , "break" , "export" , "named" , 
                     "dummy" , "dummy" , "dummy" , "kcompile" , 
                     "sfor" , "sforeach" , "sforall" , "ssetof" , 

                     "sexists" , "scompile" , "compilein"};

SList* print_obj(uint64_t old_adr);

//obj->"slot": the compiled property access keeps the slot name as a string
//literal; SKILL's -> and ~> take a symbol
void unquote_prop_names(SList *l, int depth=0){
   if(!l || depth > 400) return;
   if((l->m_atom == "getq" || l->m_atom == "getSGq" || l->m_atom == "putpropq") && l->m_list.size() >= 2){
      //before the transforms the label comes first: getq("slot" obj)
      for(int i = 0; i < 2; i++){
         SList *c = l->m_list[i];
         if(!c || c->m_list.size()) continue;
         string &a = c->m_atom;
         if(a.size() >= 3 && a[0] == '"' && a.back() == '"' &&
            a.substr(1, a.size()-2).find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_") == string::npos)
            a = a.substr(1, a.size()-2);
      }
   }
   for(auto c : l->m_list) unquote_prop_names(c, depth+1);
}

//a closure used as a value (e.g. mapcar's function) prints as its quoted
//name: every closure is a named procedure
void quote_function_values(SList *l, int depth=0){
   if(!l || depth > 400) return;
   for(auto c : l->m_list){
      if(!c) continue;
      const string &a = c->m_atom;
      if(!c->m_list.size() && a.rfind("function(",0) == 0 && a.back() == ')'){
         c->m_atom = "'" + a.substr(9, a.size()-10);
         c->m_escape = false;
      }
      quote_function_values(c, depth+1);
   }
}

//a negative number argument prints as (-1): f(a -1) reads as two arguments
//in SKILL but Pill's grammar reads a subtraction
void paren_negative_literals(SList *l, int depth=0){
   if(!l || depth > 400) return;
   for(auto c : l->m_list){
      if(!c) continue;
      const string &a = c->m_atom;
      if(!c->m_list.size() && a.size() > 1 && a[0] == '-' && (isdigit(a[1]) || a[1] == '.') &&
         a.find_first_not_of("0123456789.e+-") == string::npos)
         c->m_atom = "(" + a + ")";
      paren_negative_literals(c, depth+1);
   }
}

//quote(x) where x is already a quoted atom (a LoadLiteral symbol): drop the
//outer quote so it doesn't print as ''x
void collapse_double_quote(SList *l, int depth=0){
   if(!l || depth > 400) return;
   for(auto &c : l->m_list){
      if(c && c->m_atom == "quote" && c->m_list.size() == 1 && c->m_list[0] &&
         !c->m_list[0]->m_list.size() && c->m_list[0]->m_atom.rfind("'",0) == 0)
         c = c->m_list[0];
      collapse_double_quote(c, depth+1);
   }
}

//The decoder's own placeholder atoms are dummy_<n>_<n>; blank those, but not
//real names that happen to start with dummy_ (e.g. dummy_poly_box)
void blank_internal_dummies(SList *l, int depth=0){
   if(!l || depth > 400) return;
   const string &a = l->m_atom;
   if(a.rfind("dummy_",0) == 0 && a.size() > 6 &&
      a.find_first_not_of("0123456789_", 6) == string::npos){
      l->m_atom = "";
      l->m_forcebreak = true;
   }
   for(auto c : l->m_list) blank_internal_dummies(c, depth+1);
}

//The prog prologue decodes as prog(nil) with the body as following
//siblings: fold the rest of the block into the prog, and declare the
//unnamed locals (var_0_N) it uses
void collect_locals(SList *l, set<string> &out, int depth=0){
   if(!l || depth > 400) return;
   if(l->m_atom.rfind("var_0_",0) == 0 && !l->m_list.size()) out.insert(l->m_atom);
   for(auto a : l->m_list) collect_locals(a, out, depth+1);
}
void fold_prog(SList *l, int depth=0){
   if(!l || depth > 200) return;
   for(size_t i=0; i < l->m_list.size(); i++){
      SList *c = l->m_list[i];
      SList *v0 = (c && c->m_list.size() == 1) ? c->m_list[0] : 0;
      if(c && c->m_atom == "prog" && v0 && !v0->m_list.size() &&
         (v0->m_atom == "nil" || v0->m_atom == "" || v0->m_atom == "syms")){
         vector<SList*> body(l->m_list.begin()+i+1, l->m_list.end());
         l->m_list.resize(i+1);
         set<string> locals;
         for(auto b : body) collect_locals(b, locals);
         if(locals.size()){
            vector<SList*> lv;
            for(auto &n : locals) lv.push_back(new SList(0, n));
            c->m_list[0] = new SList(0, "", &lv);
         }
         for(auto b : body) c->m_list.push_back(b);
         if(body.empty()) c->m_list.push_back(new SList(0,"nil"));
         break;
      }
   }
   for(auto a : l->m_list) fold_prog(a, depth+1);
}

//In a call's arguments, a ?symbol in the value position after a keyword is
//data (e.g. ?right_enc ?right_enc): quote it so it isn't read as a keyword
void quote_keyword_values(SList *l, int depth=0){
   if(!l || depth > 200) return;
   bool expecting_value = false;
   for(auto a : l->m_list){
      if(!a) continue;
      bool leaf_kw = !a->m_list.size() && a->m_atom.size() > 1 && a->m_atom[0] == '?';
      if(expecting_value){
         if(leaf_kw)
            a->m_atom = "'\\" + a->m_atom;     //'\?name
         expecting_value = false;
      } else if(leaf_kw)
         expecting_value = true;
   }
   for(auto a : l->m_list)
      quote_keyword_values(a, depth+1);
}

//SKILL text for a quoted datum (list, symbol, string, number, ...)
string quoted_text(uint64_t w, int depth){
   if(!w)
      return "nil";
   uint64_t a = w & ~0x7ul;
   if(pgmap.find(PAGE(a)) == pgmap.end()){
      if((w & 3) == 1)
         return to_string(((int64_t)w) >> 2);     //fixnum in the heap: 4n+1 (n may be negative)
      return "#<core>";
   }
   if(typmap[PAGE(a)] != LIST_TYPE){
      SList *o = print_obj(w);
      return o->m_escape ? escape(o->m_atom) : o->m_atom;
   }
   if(depth > 64)
      return "(...)";
   string out = "(";
   int n = 0;
   while(w && n++ < 100000){
      a = w & ~0x7ul;
      if(pgmap.find(PAGE(a)) == pgmap.end() || typmap[PAGE(a)] != LIST_TYPE){
         out += " . " + quoted_text(w, depth+1);
         break;
      }
      uint8_t *o = (uint8_t*)(pgmap[PAGE(a)] + OFS(a));
      if(out.size() > 1) out += " ";
      out += quoted_text(*(uint64_t*)&o[8], depth+1);
      w = *(uint64_t*)&o[0x10];
   }
   return out + ")";
}

SList* print_obj(uint64_t old_adr){
   old_adr &= ~0x7ul;
   //printf("Obj @ 0x%lx %d\n", old_adr, typmap[PAGE(old_adr)]);
   if(!old_adr){
      printf("Nil");
      return new SList(0,"nil");
   }
   uint8_t *obj = (uint8_t*)(pgmap[PAGE(old_adr)] + OFS(old_adr));
   CHECK(pgmap.find(PAGE(old_adr)) != pgmap.end());

   switch(typmap[PAGE(old_adr)]){
      case FUN_TYPE: {
         return new SList(old_adr,"anon_func_" + to_hex(old_adr));
         } break;
      case LIST_TYPE: {
         //quoted literal list: rendered to text here, as one atom, so the
         //code transforms (setq -> =, operators, ...) can't rewrite data
         SList *r = new SList(old_adr, "'" + quoted_text(old_adr, 0));
         r->m_escape = false;
         return r;
         } break;
      case FLO_TYPE: {
         double d = *(double*)&obj[8];
         string flo = format_double(d);
         return new SList(old_adr,flo);
         } break;
      case STR_TYPE: {
         uint64_t ofst=*(uint64_t*)&obj[8] - orig_strtab + strtab;
         printf("\"%s\"", &buf[ofst]);
         return new SList(ofst,"\"" + string((char*)&buf[ofst]) + "\"");
         } break;
      case SYM_TYPE: {
         uint64_t ofst=*(uint64_t*)&obj[8] - orig_strtab + strtab;
         printf("Sym:\"%s\"", &buf[ofst]);
         consumed.insert(ofst);
         return new SList(ofst,string((char*)&buf[ofst]));
         } break;
      default:
         printf("Ukn Type: %d\n", typmap[PAGE(old_adr)]);
         return new SList(old_adr,"ukn_literal");
   }
   return 0;
}

#define MOV_TO_STACK(dst) do { \
        if(stack.empty()){ \
          for(auto it=dst.begin(); it!=dst.end(); it++){\
             (*it)->print(); \
          }\
        }\
        CHECK(!stack.empty()); \
        dst.push_back(stack.back()); \
        stack.pop_back(); \
   }\
   while(false)

SList *name, *proc;

#define iprintf(indent,s,...) \
   do {\
      for(int indent__indent=0; indent__indent<indent; indent__indent++){ \
         printf("   ");\
      }\
   printf(s,##__VA_ARGS__); \
   } while(false)

SList* printins(uint64_t *pofst, vector<SList*> &stack,bool force_sym=false, int indent=0){
    vector<SList*> tstack;
    uint64_t op=*(uint64_t*)&buf[*pofst];
    uint8_t code = op & 0xFF;
    uint64_t u48 = op >> 16;
    uint32_t u32 = u48;
    uint64_t u56 = op >> 8;
    uint8_t u8 = u56;
    bool do_push=false;
    SList *ret=0;


    iprintf(indent,"@0x%lX Op: 0x%lX Code: 0x%X %d\n", (*pofst-arytab)/8, op, code, !(code & 1));
    iprintf(indent,"{\n");

#if 0
    if(pgmap.find(PAGE(op)) != pgmap.end()){
          printf("Literal: 0x%lx, @0x%lx ", op, (ofst-arytab)/8);
          SList *ret =print_obj(op);
          printf("\n");
          stack.push_back(ret);
          return ret;
    }
#endif
    uint8_t raw_code = code;
    uint8_t type = 0;

    if(!(code & 1) || force_sym){
       iprintf(indent+1,"Load literal\n");
       if(pgmap.find(PAGE(op)) != pgmap.end()){
          iprintf(indent+1,"Literal: 0x%lx, @0x%lx ", op, (*pofst-arytab)/8);
          ret =print_obj(op);
          printf("\n");
          stack.push_back(ret);
          goto done;
        }else{
  //        assert(false);
       }
   //    stack.push_back(0);
       ret = new SList(0,"nil");
       goto done;
    }
    if(code & 0xc0 == 0xc0){
          iprintf(indent+1,"Push + ");
          do_push=true;
       }
       if (code & 0x80 == 0) {
         code &= 0x7f;
       } else {
         code &= 0xbf;
    }
    if(!do_push)
       iprintf(indent+1,"No Push + ");
    printf("%s\n", codeNames[code>>1]);

    type = codeTypes[code>>1];

    if(string(codeNames[code>>1]) == "Environment"){
        //SKILL++ theEnvironment(): the current lexical frame. Printed with
        //its variable names, theEnvironment('(a b ...)), so an interpreter
        //without environment objects can collect them
        //the environment is the whole lexical chain: this frame's
        //variables, then each enclosing function's (innermost first)
        string names;
        set<string> seen_names;
        uint64_t f = cur_func;
        for(int depth = 0; depth < 64; depth++){
           for(auto &n : func_args[f])
              if(seen_names.insert(n).second)
                 names += (names.size() ? " " : "") + escape(n);
           auto it = func_parent.find(f);
           if(it == func_parent.end()) break;
           f = it->second;
        }
        SList *q = new SList(*pofst, "'(" + names + ")");
        q->m_escape = false;
        vector<SList*> a{q};
        ret = new SList(*pofst, "theEnvironment", &a);
        ret->m_funccall = true;
        if(do_push)
           stack.push_back(ret);
        goto done;
    }

    if(code == 0x29 && stack.size() && is_optional_param(stack.back()->m_atom)){
        //SKILL++ defaults prologue: "if this parameter is unbound" (pops
        //the parameter); the following SetSLocalVar gives its default.
        //(The same code begins a forall over any other value.)
        iprintf(indent+1,"SDefault if unbound (skip %u)\n", u32);
        if(stack.size()){
           pending_default = 1;
           stack.pop_back();
        }
        ret = 0;
        goto done;
    }

    if (type == 0x1c) {
      iprintf(indent+1,"%d\n",u32);
      ret = new SList(*pofst,"int_1c");
      goto done;
    }else if(type == 0x10){
      iprintf(indent+1,"PCall 0x%X 0x%X 0x%X\n", code, u8, u32); //Comparison predicates
    
      vector<SList*> args;
      for(int i=0; i < u32; i++){
          MOV_TO_STACK(args);
      }
      string name = "pcall_" + to_string(u8);
      if(u8 == 0x17)
          name = "equalsp";
      else if(u8 == 0x18)
          name = "nequalsp";
      else if(u8 == 0x3)
          name = "mapcar";
      else if(u8 == 0x4)
          name = "mapcan";
      else if(u8 == 0x6)
          name = "apply";
      else if(u8 == 0xa)
          name = "divp";
      else if(u8 == 0x9)
          name = "mulp";
      else if(u8 == 0x8)
          name = "subp";
      else if(u8 == 0x7)
          name = "addp";
      else if(u8 == 0xb)
          name = "ltp";
      else if(u8 == 0xc)
          name = "lep";
      else if(u8 == 0xd)
          name = "gtp";
      else if(u8 == 0xe)
          name = "gep";
      else if(u8 == 0x12)
          name = "car"; 
      else if(u8 == 0x13)
          name = "cdr"; 
      else if(u8 == 0x10 || u8 == 0x11)
          name = "arrayindex";
      else if(u8 == 0x14)
          name = "cons";
      else if(u8 == 0x15)
          name = "eq";
      else if(u8 == 0x16)
          name = "neq";      //inferred: follows eq like nequalsp follows equalsp
      else if(u8 == 0x1f)
          name = "numberp";  //inferred from use on spacing values; unverified
      else if(u8 == 0x19)
          name = "notp"; 
      else if(u8 == 0xf)
          name = "eval";
      else if(u8 == 0x3f)
          name = "return";
      else if(u8 == 0x1d)
          name = "listp";
      else if(u8 == 0x22)
          name = "stringp";
      else if(u8 == 0x25)
          name = "fixp";
      else if(u8 == 0x26)
          name = "floatp";
      else if(u8 == 0x27)
          name = "zerop";
      else if(u8 == 0xbf)
          name = "return";

      reverse(args.begin(),args.end());
      if(name == "arrayindex" && args.size() == 3){
         //table/array store: tbl[key] = value
         vector<SList*> idx(args.begin(), args.begin()+2);
         SList *ref = new SList(0,name,&idx);
         vector<SList*> sargs;
         sargs.push_back(ref);
         sargs.push_back(args[2]);
         ret=new SList(*pofst,"setq",&sargs);
         ret->m_funccall = true;
      } else
         ret=new SList(*pofst,name,&args);
      if(do_push) 
         stack.push_back(ret);
      goto done;
    }else if(raw_code == 0x5d){ //Some sort of list
        vector<SList*> args;
        for(int i=0; i < 4; i++){
            uint64_t lofst = *pofst+(((int32_t)u32)+i)*8;
            printins(&lofst,tstack,false,indent+1);
        }
        if(tstack.size() >= 2 && tstack[0] && tstack[0]->m_atom == "quote" && tstack[1]){
           //(quote sym ...): the key is the symbol itself (case keys aren't
           //evaluated); the remaining words belong to other code
           vector<SList*> key;
           key.push_back(tstack[1]);
           ret = new SList(*pofst,"case_value",&key);
        } else
           ret = new SList(*pofst,"case_value",&tstack);
        if(do_push)
           stack.push_back(ret);
        goto done;
    }else if(type == 0x9 || type == 0x12 || type == 7 || type == 0x20  || type == 0x11 || type == 0x22){
      uint8_t atom = u8;
      iprintf(indent+1,"Atom %d %s Type: 0x%X Code: 0x%X u32: 0x%X op: 0x%lx u8:0x%X @0x%lx\n", atom, atoms[atom], type, code, u32, op, u8, (*pofst-arytab)/8);

      if(u8 == 0x20 || u8 == 0x2C || code == 0x1d) { //One arg, one literal, 1d is setq
        string extra="";
        if(code == 0x1d)
          extra = "_1d_" + to_string(u8) + "_" + to_string(u32);
        vector<SList*> args;

        uint64_t lofst = *pofst+((int32_t)u32)*8;
        args.push_back(printins(&lofst,tstack,true,indent+1));

        MOV_TO_STACK(args);
        ret = new SList(*pofst,atoms[atom] + extra,&args);
        if(do_push)
           stack.push_back(ret);
        goto done;
      }

      if(u8 == 0x15 || u8 == 0x1a || u8 == 0x18 || u8 == 0x1b || u8 == 0x41 || u8==0x14 || u8==0x17 || u8 == 0x16 || u8 == 0x8 || u8 == 0xd || u8 == 0x52 || u8 == 0x10 || u8 == 0xe || u8 == 0x19 || u8==0xf || u8==0x13) { //Just like call
        vector<SList*> args;
        if(u8 == 0x10) //Case
          u32++;
        for(uint32_t i=0; i < u32; i++){
            MOV_TO_STACK(args);
        }
        reverse(args.begin(),args.end());
        string extra = "";
        if(string("dummy") == atoms[atom] || u8 == 0xe)
          extra = "_" + to_string(u32) + "_" + to_string(u8);

        if(u8==0xe){
           for(auto it=args.begin(); it!=args.end(); it++){
                //extra += "_" + (*it)->m_atom;
                //assert((*it)->m_atom != "end_ag");
           }
        }

        ret=new SList(*pofst,atoms[atom] + extra,&args);

        if(do_push)    
           stack.push_back(ret);
        goto done;
      }

      //TODO: Probably like call
      if(u8 == 0x4e){
        vector<SList*> args;
        for(uint32_t i=0; i < u32; i++){
            if(stack.size())
               MOV_TO_STACK(args);
        }
        reverse(args.begin(),args.end());

        ret = new SList(*pofst,"let_atom_" + to_string(stack.size()) + "_" + to_string(u32), &args);

        if(do_push)    
           stack.push_back(ret);
        goto done;
      }

      if(u8 == 0x2E) { //Two args, one literal

        vector<SList*> args;
        uint64_t lofst = *pofst+((int32_t)u32)*8;
        MOV_TO_STACK(args);
        args.push_back(printins(&lofst,tstack,true,indent+1));
        MOV_TO_STACK(args);
        reverse(args.begin(),args.end());        
        ret = new SList(*pofst,atoms[atom],&args);
        if(do_push)
           stack.push_back(ret);
        goto done;
      }

      if(u8 == 0x33 || u8 == 0x32) { //postinc,postdec
         vector<SList*> args;
         MOV_TO_STACK(args);

         ret=new SList(*pofst,atoms[atom],&args);
         if(do_push)    
            stack.push_back(ret);
         goto done;
      }

      if(u8 == 0xa) { //if
        vector<SList*> args;
//        for(uint32_t i=0; i < u32; i++)
//           MOV_TO_STACK(args);
        uint32_t consumed=0;


        while((consumed < u32 || args.size() < 2) && stack.size()){
           if(stack.size() && !stack.back()){
              stack.pop_back();
              continue;
           }
           MOV_TO_STACK(args);
           consumed+=1;
           uint32_t tlen=0; 
           if(args.back()->m_atom.rfind("then",0)==0){
               SList *then=args.back();
               if(then->m_list.size() && then->m_list.back() && then->m_list.back()->m_atom == "else"){
                  SList* els = then->m_list.back();
                  stack.push_back(then);
                  then->m_list.pop_back();
                  args.pop_back();
                  args.push_back(els);
               } 
           }

           if(args.back()->m_atom.rfind("then",0)==0 || args.back()->m_atom.rfind("else",0)==0){
              tlen = args.back()->m_list.size();
              consumed += tlen;
           }

           if(args.back()->m_atom.rfind("if",0)==0){
              if(!sscanf(args.back()->m_atom.c_str(),"if_atom__%d",&tlen)){
                 if(!sscanf(args.back()->m_atom.c_str(),"if_atom_fail_%d",&tlen)){
                    iprintf(indent+1,"%s\n",args.back()->m_atom.c_str());
                    exit(0);
                 }
              } 
//              consumed += tlen -1;

           }

           if(args.back()->m_atom.rfind("compile",0)==0){
              consumed--;
           }
        }

        string fail="";
        if(consumed!=u32)
          fail="fail";
        if(u32==2) //Extra one for some reason
          MOV_TO_STACK(args);
        reverse(args.begin(),args.end());        
        ret = new SList((*pofst)+2,"if_atom_" + fail + "_" + to_string(u32) + "_" + to_string(consumed) + "_" + to_string(args.size()) + "_" + to_string(stack.size()), &args);
        //if(code == 0xb)
        //   ret->m_atom = "weird_if";
        if(fail=="fail"){
           printf("\n");
           iprintf(indent+1,"IF FAIL********************* %s u32:%d consumed:%d tstack:%ld\n", name->m_atom.c_str(), u32, consumed, tstack.size());
           for(auto it=args.begin(); it!=args.end(); it++){
              printf("\n");
              iprintf(indent+1,"********IF ARG\n");
              (*it)->print();
              printf("\n");
              iprintf(indent+1,"********END IF ARG\n");
           }
           printf("\n");
           iprintf(indent+1,"END IF FAIL*********************\n");
        }

        if(do_push)
           stack.push_back(ret);

        ret->print();
        goto done;
      }         

      if(u8 == 0x11) { //case
        ret = new SList(*pofst,"case_atom");
        //if(do_push)
        //   stack.push_back(ret);
        goto done;
      }         

      if(u8 == 0x4 || u8 == 0x5 || u8 == 0x6){
         ret = new SList(*pofst,"call_atom");
         goto done;
      }

      if(u8 == 0x1) { //unknown
        ret = new SList(*pofst,"ukn1_atom");
        //if(do_push)
        //   stack.push_back(ret);
        goto done;
      }  

      if(u8 == 0x2) { //unknown
        ret = new SList(*pofst,"ukn2_atom");
        //if(do_push)
        //   stack.push_back(ret);
        goto done;
      }  

      if(u8 == 0x3) { //unknown
        ret = new SList(*pofst,"ukn3_atom");
        //if(do_push)
        //   stack.push_back(ret);
        goto done;
      }  

#if 0
      if(u8 == 0xe) { //when
         vector<SList*> args;
         MOV_TO_STACK(args);
         SList *ret = new SList(ofst,"when_atom_" + to_string(u32));
         if(do_push)
           stack.push_back(ret);
         return ret;         
      }
#endif
//TODO: sometimes length is one word longer than it appears. Particularly if block+1 is a tail call
      if( u8 == 0xb || u8 == 0xc) { //Then/else - One arg
        iprintf(indent+1,"%s: 0x%X 0x%X 0x%X 0x%lX %s\n",u8==0xc?"Else":"Then",type,u8, code, u48, atoms[atom]); 
        
        vector<SList*> args, pruned,real;
        uint64_t bofst = *pofst;
        int i=0;
        int32_t fludge=0;
        uint64_t tofst=0;
        for(tofst=(*pofst)+8; tofst < bofst + u32*8 + fludge + (u8==0xc?-8:0); tofst+=8){
           uint64_t hofst = tofst;
           args.push_back(printins(&tofst,tstack,false,indent+1));
           CHECK(tofst);
           i++;
           iprintf(indent+1,"%s: %d %ld %d %ld %ld\n", u8==0xc?"ELSE":"THEN",i, (tofst - bofst)/8, u32, args.size(), tstack.size());
        }

        iprintf(indent+1,"%s End: 0x%X 0x%X 0x%X 0x%lX %s\n",u8==0xc?"Else":"Then",type,u8, code, u48, atoms[atom]); 


#if 1
        for(auto it=tstack.begin(); it!=tstack.end(); it++){
            if((*it)->m_atom == "foreach_begin") //Check if it is a dummy atom
                continue;
            if((*it)->m_atom == "for_begin")
                continue;
            if((*it)->m_atom == "for_check")
                continue;
            if((*it)->m_atom == "foreach_check")
                continue;
            if((*it)->m_atom == "forall_check")
                continue;
            if((*it)->m_atom == "exists_begin")
                continue;
            if((*it)->m_atom == "exists_check")
                continue;

//            if((*it)->m_atom == "nil")
//                continue;
            real.push_back(*it);
           //if(!*it || consumed.find((*it)->m_ofst) != consumed.end())
            //    continue;

            pruned.push_back(*it);
        }
#else
        pruned.push_back(args.back());
#endif
        if(!pruned.size()){
            if(real.size())
              pruned.push_back(real.back());
            else{
               iprintf(indent+1,"Hmm: %ld, %ld\n", args.size(), tstack.size());
               for(int i=0; i < args.size(); i++){
                  printf("%s\n", args[i]->m_atom.c_str());
               }
               if(args.size())
                 pruned.push_back(args.back());
               //exit(0);
              //assert(false);
            }
        }

        ret = 0;
        if(u8 == 0xb)
           ret = new SList(*pofst,"then" + to_string(u32),&pruned);
        else
           ret = new SList(*pofst,"else",&pruned);

        if(do_push)
           stack.push_back(ret);

        *pofst = tofst-8;

        goto done;
      }

      if(u8 == 0 && code == 0x3b){ //Verify fun
         //if(do_push) 
         //  stack.push_back(stack.back());
         CHECK(stack.size());
         ret = stack.back();
         goto done;
      }

      if(u8 == 0 && (code == 1 || code == 0)){
         ret = 0;
         if(code == 0){
            ret = new SList(*pofst,"nil");
         }else{
            ret = new SList(*pofst,"atom_inline_" + to_string(u32));
         }
         if(do_push)
            stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0x1B){
         ret = new SList(*pofst,"set_sglobal");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0xF){
         ret = new SList(*pofst,"push");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0x1F){
         ret = new SList(*pofst,"unless");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0x21){
         ret = new SList(*pofst,"for_begin");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0x23){
         ret = new SList(*pofst,"for_check");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0x25){
         ret = new SList(*pofst,"foreach_begin");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0x27){
         ret = new SList(*pofst,"foreach_check");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && (code == 0x28 || code == 0x29)){
         ret = new SList(*pofst,"forall_begin");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0x2B){
         ret = new SList(*pofst,"forall_check");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0x2d){
         ret = new SList(*pofst,"exists_begin");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0x2f){
         ret = new SList(*pofst,"exists_check");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0x31){
         ret = new SList(*pofst,"setof_begin");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      if(u8 == 0 && code == 0x33){
         ret = new SList(*pofst,"setof_check");
         //if(do_push)
         //   stack.push_back(ret);         
         goto done;
      }

      fprintf(stderr, "UNKNOWN OP type 0x%x u8 0x%x code 0x%x u32 0x%x\n", type, u8, code, u32);
      CHECK(false);
      
    }else if(type == 0x1d || type == 0x3){
        iprintf(indent+1,"Load pcrel: type: 0x%X u8: 0x%X code: 0x%X u32: 0x%X @0x%lX\n",type,u8, code, u32, (*pofst-arytab)/8); 
        uint64_t lofst = *pofst+((int32_t)u32)*8;
        uint64_t lit = *(uint64_t*)&buf[lofst];
        ret = printins(&lofst,tstack,true,indent+1);
        //LoadLiteral (type 3) of a symbol is a quoted symbol; type 0x1d
        //(RefSGlobalVar/Func) references a global by name and stays bare
        if(type == 0x3 && ret && lit && !(lit & 1) && pgmap.count(PAGE(lit & ~0x7ul)) &&
           typmap[PAGE(lit & ~0x7ul)] == SYM_TYPE && ret->m_atom.size() &&
           ret->m_atom != "t" && ret->m_atom != "nil" && ret->m_atom[0] != '?'){
           ret = new SList(ret->m_ofst, "'" + escape(ret->m_atom));
           ret->m_escape = false;
        }
        if(do_push)
           stack.push_back(ret);
        goto done;
    }else if(type == 0x6){
        //Load constant
        iprintf(indent+1,"Imm: 0x%X 0x%X 0x%X 0x%lX 0x%lX @0x%lX\n",type,u8, code, u48, u56, (*pofst-arytab)/8); 

        ret = new SList(*pofst,string(to_string(((int64_t)(u56<<8))>>10)));
        if(do_push)
           stack.push_back(ret);
        goto done;
    }else if(type == 0x1a){
        //Load constant //TODO: true
        iprintf(indent+1,"Create nil 0x%X 0x%lX, 0x%X @0x%lX\n",u8, u48, code, (*pofst-arytab)/8);
        CHECK(u8 == 0x51 || u8 == 0xB1 || u8 == 0 || u8 == 0xa2);
        ret = 0;
        if(code == 0x81)
           ret = new SList(*pofst,"nil");
        else
           ret = new SList(*pofst,"t");

        if(do_push)
           stack.push_back(ret);
        goto done;
    }else if(type == 0xf){
        //Lots of different types of calls
        iprintf(indent+1,"Call: 0x%X 0x%X 0x%X 0x%X\n",type,u8, code, u32);
        vector<SList*> args;
        for(uint32_t i=0; i < u32; i++){
            MOV_TO_STACK(args);
        }
        reverse(args.begin(),args.end());

        if(stack.empty()){
           for(auto it=args.begin(); it!=args.end(); it++){
             (*it)->print();
           }
           CHECK(false);
        } 

        iprintf(indent+1,"SCall: 0x%X 0x%X 0x%X 0x%X %s\n",type,u8, code, u32, stack.back()->m_atom.c_str());

        {
           //a closure called directly (e.g. TailICall) is named function(label)
           string fname = stack.back()->m_atom;
           if(fname.rfind("function(",0) == 0 && fname.back() == ')')
              fname = fname.substr(9, fname.size()-10);
           ret=new SList(*pofst,fname,&args);
           ret->m_funccall = true;
        }
        ret->m_funccall=true;

        stack.pop_back();
        stack.push_back(ret); 
        CHECK(do_push);
        goto done;
    }else if(type == 0x2 && u8 == 0x4E){
        //SKILL++: call the closure under the arguments (how let/lambda forms
        //compile): pop u32 args, then the function
        iprintf(indent+1,"ICall closure: %u args\n", u32);
        vector<SList*> args;
        for(uint32_t i=0; i < u32; i++)
           MOV_TO_STACK(args);
        reverse(args.begin(),args.end());
        CHECK(!stack.empty());
        SList *fn = stack.back();
        stack.pop_back();
        string fname = fn->m_atom;
        if(fname.rfind("function(",0) == 0 && fname.back() == ')')
           fname = fname.substr(9, fname.size()-10);
        ret = new SList(*pofst, fname, &args);
        ret->m_funccall = true;
        stack.push_back(ret);
        goto done;
    }else if(type == 0x2){
        //Appears related to optional
        iprintf(indent+1,"ICall: 0x%X 0x%X 0x%X 0x%X SS: %ld\n",type,u8, code, u32, stack.size());
 
        uint64_t lofst = *pofst+((int32_t)u32)*8;
        SList *li = printins(&lofst,tstack,true,indent+1);
        iprintf(indent+1,"SCall: 0x%X 0x%X 0x%X 0x%X %s\n",type,u8, code, u32, li->m_atom.c_str());
        ret = new SList(*pofst,"@optional");
        ret->m_list.push_back(li);

        CHECK(!stack.empty()); 
        stack.pop_back();
        stack.push_back(ret); 
        CHECK(do_push);
        goto done;
    }else if(type == 0xa){
        //Lots of different types of calls
        iprintf(indent+1,"NCall: 0x%X 0x%X 0x%X 0x%X\n",type,u8, code, u32);
        vector<SList*> args;
        MOV_TO_STACK(args);
        reverse(args.begin(),args.end());
        ret=new SList(*pofst,"ncall",&args);
        CHECK(!stack.empty()); 
        stack.pop_back();
        stack.push_back(ret); 
        CHECK(do_push);
        goto done;
    }else if(type == 0xd){
        //u8 is nops, u32 is pc+ofst to symbol table
        bool prog = code >> 1 == 9;

        SList* syms = new SList(0,"syms");
        vector<SList*> v;
        v.push_back(syms);
        for(uint8_t i=0;  i < u8; i++){
           uint64_t lofst = *pofst+(u32+i)*8;
           SList *t = printins(&lofst,tstack,true,indent+1);
           consumed.insert(t->m_ofst);
           syms->m_list.push_back(t);
        }
        iprintf(indent+1,"Let: 0x%X 0x%X 0x%X 0x%lX @0x%lX\n",type,u8, code, u48, (*pofst-arytab)/8);
        if(!prog){
           CHECK(stack.size()>=u8); 
           stack.resize((stack.size()>=u8)?stack.size()-u8:0);
        }
        ret = new SList(*pofst,prog?"prog":"let",&v);
        if(do_push)
           stack.push_back(ret); 
        goto done;
#if 0
    }else if(type == 0x9){
        printf("PutProp: 0x%X 0x%X 0x%X 0x%lX @0x%lX %s\n",type,u8, code, u48, (ofst-arytab)/8, atoms[u8]); 
        uint64_t lofst = ofst+u32*8;
        vector<SList*> tstack,args;
        SList *t = printins(&lofst,tstack,true);
        args.push_back(t);
        SList *ret = new SList(ofst,string("putpropq_") + atoms[u8],&args);
        if(do_push)
           stack.push_back(ret);
        return ret;
#endif
    }else if(type == 0x13){
        iprintf(indent+1,"Compile: 0x%X 0x%X 0x%X 0x%lX @0x%lX\n",type,u8, code, u48, (*pofst-arytab)/8); 
        ret = 0;
        vector<SList*> args;
        if(code == 7 && u8 == 0 && u32 == 0){
           //FuncReturn after a value in tail position (e.g. a tail cond's
           //clauses): control flow only, nothing to push
           goto done;
        }
        if(code == 5){
           ret = new SList(*pofst,"kcompile");
           //Done
           *pofst=0;
           if(do_push)
              stack.push_back(ret);
        }else{
#if 0
           iprintf(indent+1,"%s: 0x%X 0x%X 0x%X 0x%lX %s\n",u8==0xc?"Else":"Then",type,u8, code, u48, "compile"); 
         
           vector<SList*> args, pruned;
           uint64_t bofst = *pofst;
           int i=0;
           for(uint64_t tofst=*pofst+8; tofst < bofst + u32*8 -8; tofst+=8){
              //uint64_t hofst = tofst;
              args.push_back(printins(&tofst,tstack,false,indent+1));
              CHECK(tofst);
              i++;
              iprintf(indent+1,"%s: %d %ld %d %ld %ld\n", u8==0xc?"ELSE":"THEN",i, (tofst - bofst)/8, u32, args.size(), tstack.size());
           }

           iprintf(indent+1,"%s End: 0x%X 0x%X 0x%X 0x%lX %s\n",u8==0xc?"Else":"Then",type,u8, code, u48, "compile"); 
           *pofst += u32*8-8;

#endif
           ret = new SList(*pofst,"compile_" + to_string(u8) + "_" + to_string(code) + "_" + to_string(u32),&args);

           if(do_push)
              stack.push_back(ret);
        }

        goto done;
    }else if(type == 0x1e){
        //RefSLocalVar idx, RefSLexVar depth idx, LRefLexVar depth idx
        uint32_t depth = (code>>1) == 0x47 ? 0 : u8;
        string v = var_name(depth, u32);
        iprintf(indent+1,"%s: depth %u idx %u -> %s\n", codeNames[code>>1], depth, u32, v.c_str());
        ret = new SList(*pofst, v);
        if(do_push)
           stack.push_back(ret);
        goto done;
    }else if(type == 0x21 && ((code>>1) == 0xa || (code>>1) == 0xb || (code>>1) == 0xc)){
        //DefSLocalVar / SetSLocalVar idx, SetSLexVar depth idx: pop one value
        uint32_t depth = (code>>1) == 0xc ? u8 : 0;
        string v = var_name(depth, u32);
        iprintf(indent+1,"%s: depth %u idx %u -> %s\n", codeNames[code>>1], depth, u32, v.c_str());
        vector<SList*> args;
        //synthetic nodes get offset 0: a child's offset is marked consumed,
        //and sharing the statement's own offset would drop the statement
        args.push_back(new SList(0, v));
        if(stack.size())
           MOV_TO_STACK(args);
        if(args.size() == 2 && args[1] && args[1]->m_atom == "return" && pending_default < 0){
           //prog's return(x) stores x in the prog's result slot: the store is
           //an implementation detail, the source is just return(x), which
           //the return op already produced as a statement
           ret = 0;
           goto done;
        }
        ret = new SList(*pofst, "setq", &args);
        ret->m_funccall = true;
        if(pending_default >= 0){
           //unless(boundp('v) v = default)
           pending_default = -1;
           vector<SList*> bargs;
           bargs.push_back(new SList(0, "'" + v));
           SList *bp = new SList(0, "boundp", &bargs);
           bp->m_funccall = true;
           vector<SList*> uargs;
           uargs.push_back(bp);
           ret->m_ofst = 0;
           uargs.push_back(ret);
           ret = new SList(*pofst, "unless", &uargs);
           ret->m_funccall = true;
           goto done;      //a statement: don't leave it on the stack
        }
        if(do_push)
           stack.push_back(ret);
        goto done;
    }else if(type == 0x21){
        iprintf(indent+1,"SetVar: 0x%X 0x%X 0x%X 0x%lX @0x%lX\n",type,u8, code, u48, (*pofst-arytab)/8);   

        vector<SList*> args;
        string fail="";
        for(uint32_t i=0; i < u32; i++){
            if(stack.size())
               MOV_TO_STACK(args);
            else
               fail = "fail";
        }
        reverse(args.begin(),args.end());
      
        ret = new SList(*pofst,"setvar_" + fail + "_" + to_string(u32) + "_" + to_string(stack.size()), &args);
        if(do_push)
           stack.push_back(ret); 
        goto done;
    }else if(type == 0x19){
        iprintf(indent+1,"DebugBreak: 0x%X 0x%X 0x%X 0x%lX @0x%lX\n",type,u8, code, u48, (*pofst-arytab)/8);   
        ret = new SList(*pofst,"debugbreak_" + to_string(u32));
//        if(do_push)
//           stack.push_back(ret); 
        goto done;
    }else if(type == 0x1F){
        iprintf(indent+1,"LoadFunc: 0x%X 0x%X 0x%X 0x%lX @0x%lX\n",type,u8, code, u48, (*pofst-arytab)/8);   

        uint64_t lofst = *pofst+(u32)*8;
        SList *t = printins(&lofst,tstack,true,indent+1);
        uint64_t adr=0;
        CHECK(sscanf(t->m_atom.c_str(),"anon_func_%lx", &adr)==1);
        if(cell_to_start.count(adr))
           ret = new SList(*pofst,"function(" + func_label(cell_to_start[adr]) + ")");
        else {
           adr -= 0x20;
           ret = new SList(*pofst,"loadfunc_" + to_string(u32) + "_anon_func_" + to_hex(adr));
        }
        if(do_push)
           stack.push_back(ret); 
        goto done;
    }else{ 
        iprintf(indent+1,"Ukn: 0x%X 0x%X 0x%X 0x%lX 0x%X @0x%lX\n",type,u8, code, u48, u32, (*pofst-arytab)/8); 
    }
done:
    iprintf(indent,"}\n");
    return ret;
}

void dump_func(uint64_t ofst, Func func, string single_func){
#if 1
   vector<SList*> stack;
   vector<SList*> exprs;
   printf("\n\n*****Begin op dump*****\n\n");
   uint64_t func_index = (ofst-arytab)/8;
   cur_func = func_index;
   uint64_t nofst = ofst;//*(uint64_t*)&buf[ofst];
   if(g_nameless){
      name = new SList(0, func_label(func_index));
   } else {
      vector<SList*> name_stack;          //the name word is not code
      if(g_shifted.count(func_index)){
         nofst += 8;
         ofst += 8;
      }
      name = printins(&nofst,name_stack,true,0);
      ofst += 8;
      //the name word: a method's reads "/* (Class) */ generic", a closure's is
      //its own function object; use the --names label, or the anonymous
      //label when the word is not a plain symbol
      const string &a = name->m_atom;
      bool plain = !a.empty() && a != "nil" && a.compare(0, 9, "anon_func") != 0;
      for(char ch : a)
         if(!(isalnum((unsigned char)ch) || ch == '_' || ch == '?'))
            plain = false;
      if(func_names.count(func_index) || !plain)
         name = new SList(0, func_label(func_index));
   }
   name->m_forceparen=true;
   printf("CD: Name %s\n", name->m_atom.c_str());
   if(single_func != "" && name->m_atom != single_func)
      return;
   if(true){
      //parameter list as SKILL: names (escaped as symbols), unescaped
      //@optional/@key/@rest markers, and (name default) pairs
      for(auto &p : func_proto[func_index]){
         printf("CD: Arg %s\n", p.c_str());
         SList *a;
         if(p == "@optional" || p == "@key" || p == "@rest" || p == "@aux"){
            a = new SList(0, p);
            a->m_escape = false;
         } else if(p.size() > 2 && p[0] == '(' && p.back() == ')'){
            string inner = p.substr(1, p.size()-2);
            size_t sp = inner.find(' ');
            vector<SList*> kv;
            kv.push_back(new SList(0, inner.substr(0, sp)));
            kv.push_back(new SList(0, sp == string::npos ? "nil" : inner.substr(sp+1)));
            a = new SList(0, "", &kv);
         } else
            a = new SList(0, p);
         name->m_list.push_back(a);
      }
   } else
   for(uint32_t i=0; i < func.m_args; i++){
      uint64_t nofst = ofst;//*(uint64_t*)&buf[ofst];
      SList *arg = printins(&nofst,stack,true,0);
      printf("CD: Arg %s\n", arg->m_atom.c_str());
      name->m_list.push_back(arg);
      ofst += 8;
   }

   proc = new SList(0,"procedure");
   proc->m_list.push_back(name);
   consumed.insert(0);
   

   uint64_t body_start = func_body[func_index] - func_index;
   ofst = arytab + func_body[func_index]*8;
   for(uint32_t i=body_start; i < func.m_len; i++){
      SList *plist=0;
      uint64_t tofst=ofst;
      if(plist = printins(&ofst,stack,false,0))
         exprs.push_back(plist);
      if(ofst==0)
         break;
//      if(ofst==tofst)
         ofst+=8;
   }

   printf("\n\nCD:*****Begin code dump*****\nCD: ");
   printf("CD: Name %s\n", name->m_atom.c_str());
   vector<SList*> pruned;

   //SKILL++ methods/closures don't start with their name (often the first
   //argument instead), so names repeat: keep every function by adding its
   //position in the code array
   //file systems limit a name to 255 bytes: a deep closure's label is cut
   //(its procedure keeps the full label; the file name only has to be unique)
   string file_label = name->m_atom;
   if(file_label.size() > 200)
      file_label = file_label.substr(0, 120) + "__" + to_hex(std::hash<string>{}(file_label) & 0xffffffff);
   fs::path output_path = output_dir / (file_label + "@" + to_hex(func_index) + ".il");

   //the last expression is the function's value: keep it even when it is a
   //bare atom (let bodies ending in their result variable)
   SList *last_expr = nullptr;
   for(auto it=exprs.begin(); it!=exprs.end(); it++)
      if(*it && consumed.find((*it)->m_ofst) == consumed.end() &&
         (*it)->m_atom != "kcompile" && (*it)->m_atom != "scompile" &&
         (*it)->m_atom.rfind("dummy",0) != 0)
         last_expr = *it;

   for(auto it=exprs.begin(); it!=exprs.end(); it++){
#if 1
      if(!(*it))
         continue;
      if(consumed.find((*it)->m_ofst) != consumed.end())
         continue;
      if(!(*it)->m_list.size() && !(*it)->m_funccall && (*it)->m_atom != "return" && (*it)->m_atom.rfind("'",0) != 0 &&
         !(*it == last_expr && (pruned.size() || is_literal_atom((*it)->m_atom)) &&
           (*it)->m_atom.size() && (*it)->m_atom[0] != '@'))
         continue;

      if((*it)->m_atom == "@optional"){
         name->m_list.push_back(*it);
         continue;
      }

      pruned.push_back(*it);
   }
#endif
   for(auto it=pruned.begin(); it!=pruned.end(); it++)
      proc->m_list.push_back(*it);
   //functions with no code (e.g. generic function stubs) still need a body
   if(proc->m_list.size() == 1)
      proc->m_list.push_back(new SList(0,"nil"));

   printf("\nCD: **********Pre transform********\n");
   print_reset(0);
   proc->print();

   unquote_prop_names(proc);
   paren_negative_literals(proc);
   quote_function_values(proc);
   rename("notp","!",proc);
   rename("addp","+",proc);
   rename("subp","-",proc);
   rename("divp","/",proc);
   rename("mulp","*",proc);
   rename("equalsp","==",proc);
   rename("nequalsp","!=",proc);
   rename("ltp","<",proc);
   rename("lep","<=",proc);
   rename("gtp",">",proc);
   rename("gep",">=",proc);
   rename("and","&&",proc);
   rename("or","||",proc);
   rename("arrayindex","[",proc);

   renames("setq_","setq",proc);
   rename("setq","=",proc);
   rename("getSGq","~>",proc);
   rename("getq","->",proc);
   rename("range",":",proc);

   rpn("*",proc);
   rpn("+",proc);
   rpn("-",proc);
   rpn("/",proc);
   rpn("=",proc);
   rpn("~>",proc);
   rpn("->",proc,true);
   rpn("==",proc);
   rpn("[",proc);
   rpn("!=",proc);
   rpn(":",proc);
   rpn("<",proc);
   rpn("<=",proc);
   rpn(">",proc);
   rpn(">=",proc);
   rpn("&&",proc);
   rpn("||",proc);

   mov_inside("postincrement",proc);
   mov_inside("postdecrement",proc);

   rename("postincrement","++",proc);
   rename("postdecrement","--",proc);

   mov_inside_front("minus",proc);
   rename("minus","-",proc);   //the enclosing group prints the parens
   quote_keyword_values(proc);
   fold_prog(proc);
   rename("return","return",proc,[](SList*t) {t->m_forceparen=true;});   //return() even without a value

   callablefix(proc);

   collapse_double_quote(proc);
   mov_inside_front("quote",proc);
   rename("quote","'",proc,[](SList*t) {t->m_noparen=true;});

   rename("case_value","",proc);
   renames("when_","when",proc);
   renames("if_atom_","if",proc);
   renames("then","then",proc,[](SList*t) {t->m_noparen=true;});
   renames("else","else",proc,[](SList*t) {t->m_noparen=true;});
   blank_internal_dummies(proc);
   renames("setvar_","setvar",proc);
   renames("let_atom_","setvar",proc);
   //renames("atom_inline_","setvar",proc);
   

   popback("case",proc);

   rot_back("setvar",&proc);
   rename("syms","",proc);
   setsgq(proc);
   putpropq(proc);

   del_to_parent("compile_",proc);
   del_to_parent("_sprintf",proc);
   insert_nil("sprintf",proc,[](SList*t) {t->m_funccall=true;});

   forfactor(proc);
   foreachfactor("foreach",proc);
   foreachfactor("setof",proc);
   foreachfactor("forall",proc);
   foreachfactor("exists",proc);
   arrayfix(proc);
   //condfix(proc);
   staticfactor(proc);
   postfactor(proc);
   elsefix(proc);     //what an if spans after its then branch runs when the condition fails

   printf("\nCD: **********Post transform********\nCD: ");

   FILE *f = fopen(output_path.c_str(),"w+");
   if(!f)
      throw DecodeError("cannot write " + output_path.string());
   print_reset(f);
   proc->print();
   printf("\n");
   fprintf(f,"\n");
   fclose(f);
   print_reset(0);   //don't let later debug printing write to the closed file

   //trees can share nodes, so recursive delete double frees; this is a
   //short-lived batch tool, so just leak them
   //delete proc;
   proc = 0;

   if(single_func != "")
      exit(0);
#endif
}

int main(int argc, char** argv){
   vector<uint64_t> strings, syms, lists;
   vector<Func> funcs;
   vector<uint64_t> func_addrs;

   args::ArgumentParser parser("Daenerys - Cadence context decompiler", "To generate code, typically pipe such as: ./daenerys foo.cdn | grep CD: | cut -c 5-");
   args::HelpFlag help(parser, "HELP", "Show this help menu.", {'h', "help"});
   args::ValueFlag<int> max_funcs(parser, "MAX", "Maximum number of functions to process.", {'m',"max-funcs"},-1);
   args::ValueFlag<string> func_name(parser, "FUNC", "Process single function with name.", {'f',"func"},"");
   args::ValueFlag<string> lambda_prefix(parser, "PREFIX", "Prefix for anonymous function labels (lambda_...), to keep several contexts apart.", {'p',"prefix"},"");
   args::ValueFlag<string> names_file(parser, "NAMES", "File of 'index name' lines (hex code word index) naming functions, e.g. SKILL++ methods.", {'n',"names"},"");
   args::Flag recursive(parser, "recursive", "With --index: also process every closure nested in that function.", {'r',"recursive"});
   args::ValueFlag<string> func_index(parser, "INDEX", "Process only the function whose code starts at this word index (hex, as in @0x... in the dump).", {'i',"index"},"");

   args::Positional<string> input(parser, "INPUT", "Input context file.", args::Options::Required);
   args::Positional<string> output(parser, "OUTPUT", "Output directory.", args::Options::Required);

   try {
      parser.ParseCLI(argc, argv);
   }
   catch (args::Help) {
      std::cout << parser;
      return 0;
   }
   catch (args::ParseError e) {
      std::cerr << e.what() << std::endl;
      std::cerr << parser;
      return 1;
   }
   catch (args::ValidationError e) {
      std::cerr << e.what() << std::endl;
      std::cerr << parser;
      return 1;
   }

   if(! fs::exists(fs::status(args::get(output)))){
      fs::create_directory(args::get(output));
   }

   assert(fs::is_directory(fs::status(args::get(output))));      
   output_dir = args::get(output);
 
   //Load entire file into memory
   FILE* f = fopen(args::get(input).c_str(),"r");
   if(!f){
       printf("Could not open file %s\n", args::get(input).c_str());
       exit(0);
   }
   fseek(f,0,SEEK_END);
   size_t sz = ftell(f);
   fseek(f,0,SEEK_SET);
   //zero padding past the end, so a short read of the last block stays in bounds
   buf = (uint8_t*)valloc(sz + 4096);
   memset(buf, 0, sz + 4096);
   if(fread(buf,1,sz,f) != sz){
       fprintf(stderr, "Could not read %s\n", args::get(input).c_str());
       return 1;
   }
   fclose(f);

   //Only the 64-bit context layout is understood. A malformed or other file
   //must stop here: walking it with the wrong offsets reads far out of bounds.
   auto bad = [&](const char* why){
       fprintf(stderr, "%s: %s\n", args::get(input).c_str(), why);
       exit(1);
   };
   if(sz < 0x98)
       bad("too short to be a context file");
   if(*(uint16_t*)&buf[0] == 0x32 && *(uint16_t*)&buf[2] != 0)
       bad("this is a 32-bit context; daenerys reads 64-bit contexts only "
           "(Virtuoso installs keep those in a 64bit/ directory beside the 32-bit ones)");

//   buf -= 8;
   uint64_t ofst=0;
   //Extract fields from header
   uint64_t ulong = *(uint64_t*)&buf[0x10];
   uint32_t uint = *(uint32_t*)&buf[0x18];

   printf("Long 0x%lX int 0x%X\n", ulong, uint);

   uint32_t version = *(uint32_t*)&buf[0x20];
   printf("Version 0x%X\n", version);

   uint32_t hdr_size = *(uint16_t*)&buf[0x30];

   //buf+=12;

   uint32_t nns = *(uint32_t*)&buf[0x48];
   uint32_t narrays = *(uint32_t*)&buf[0x60];
   uint32_t nstrings = *(uint32_t*)&buf[0x70];
   orig_strtab = *(uint64_t*)&buf[0x78];
   uint64_t orig_arytab = *(uint64_t*)&buf[0x40];

   uint32_t nuts = *(uint32_t*)&buf[0x88];
   uint32_t nblocks = *(uint32_t*)&buf[0x90];

   printf("Number of blocks: 0x%X, hdr_size: 0x%X, arrays: 0x%X, uts: 0x%X, strings: 0x%X, nss: 0x%X\n", nblocks, hdr_size, narrays, nuts, nstrings, nns);
   printf("%lx %lx\n", orig_arytab, orig_strtab);

   printf("lname 0x%lX\n", 0x12717-0xffc8+orig_strtab);

   if(hdr_size > sz || 0x98 + (uint64_t)nblocks*8 > sz)
       bad("header does not fit the file; not a 64-bit context?");

   ofst+=hdr_size;
   //exit(0);
   for(uint32_t i = 0; i < nblocks; i++){
       if(ofst + 0x20 > sz)
           bad("block table runs past the end of the file; not a 64-bit context?");

       uint8_t *ukn8 = (uint8_t*)&buf[ofst];
       uint16_t *ukn16 = (uint16_t*)&buf[ofst];
       uint64_t *ukn64 = (uint64_t*)&buf[ofst];
       //ukn1 = __bswap_64(ukn1);
       uint16_t cell_size = ukn16[0];
       uint16_t block_size = ukn16[2];
       uint16_t cell_type = ukn16[1];
       uint64_t orig_addr = *(uint64_t*)&buf[0x98+i*8];

       if(block_size > 4096 || cell_size == 0)
           bad("bad block header; not a 64-bit context?");
       if(ofst + 0x20 + (block_size / cell_size) * cell_size > sz)
           bad("block runs past the end of the file; truncated?");

       //Blocks are limited to 4k in size and get mapped to a new page
       uint8_t* new_block = (uint8_t*)valloc(4096);
       memcpy(new_block,&buf[ofst],4096);
       pgmap[PAGE(orig_addr)] = (uint64_t)new_block;
       typmap[PAGE(orig_addr)] = cell_type;
       printf("Orig 0x%lx 0x%X 0x%X %X\n", orig_addr, block_size, cell_size, cell_type);
       ofst += 0x20;

       //printf("Ukn1 0x%llX\n", *(uint64_t*)ukn8);
       //assert(block_size % cell_size == 0);
       uint16_t cnt = block_size / cell_size;
       for(uint32_t j=0; j < cnt; j++){
//           printf("At 0x%lX type: %x\n", ofst, cell_type);
#if 1
           if(cell_type == 0x1) { //Function
        printf("block %3u orig 0x%lX Cell Size %3d Type %d Size %6d Flags %6x\n", i, *(uint64_t*)&buf[0x98+i*8]
                          ,cell_size,cell_type,block_size,ukn16[3]);
                          //CONCAT44(uVar45,(uint)puVar31[3]),puVar31 + 6);
        printf("block 0x%lX, 0x%lX, 0x%lX\n", ukn64[1],ukn64[2],ukn64[3]); ////Name of context
              printf("Fun1 0x%X 0x%X\n", *(uint32_t*)&buf[ofst+0], *(uint32_t*)&buf[ofst+4]); 
              printf("Fun2 0x%lx\n", *(uint64_t*)&buf[ofst+8]);
              printf("Fun3 0x%lx\n", *(uint64_t*)&buf[ofst+0x10]);
              printf("Fun4 0x%lx\n", *(uint64_t*)&buf[ofst+0x18]);
              funcs.push_back(Func(*(uint16_t*)&buf[ofst+6], *(uint16_t*)&buf[ofst+4]));
              func_addrs.push_back(orig_addr + 0x20 + j * cell_size);
           }
#endif
           if(cell_type == 0x2) { //List
        printf("block %3u orig 0x%lX current 0x%lX Cell Size %3d Type %d Size %6d Flags %6x\n", i, orig_addr, &buf[ofst]
                          ,cell_size,cell_type,block_size,ukn16[3]);
                          //CONCAT44(uVar45,(uint)puVar31[3]),puVar31 + 6);
        printf("block 0x%lX, 0x%lX, 0x%lX\n", ukn64[1],ukn64[2],ukn64[3]); ////Name of context

              printf("Lis0 0x%x\n", *(uint8_t*)&buf[ofst+4]);
              printf("Lis1 0x%lx\n", *(uint64_t*)&buf[ofst]);
              printf("Lis1 0x%lx\n", *(uint64_t*)&buf[ofst+8]);
              printf("Lis2 0x%lx\n", *(uint64_t*)&buf[ofst+0x10]);
              printf("List @ 0x%lx\n",( (uint64_t)(orig_addr + 0x20 + j * cell_size)));

              lists.push_back( (uint64_t)(orig_addr + 0x20 + j * cell_size));

           }

           if(cell_type == 0x9) { //String
              printf("Str1 0x%lX\n", *(uint64_t*)&buf[ofst]);
              printf("Str2 %lX\n", *(uint64_t*)&buf[ofst+8]);
              strings.push_back( *(uint64_t*)&buf[ofst+8]);
           }

#if 0

           if(cell_type == 0x3) { //Fixnum

           }
           if(cell_type == 0x5) { //Symbol
              printf("Sym1 0x%lX\n", *(uint64_t*)&buf[ofst]);
              printf("Sym2 %lX\n", *(uint64_t*)&buf[ofst+8]);
              printf("Sym3 %lX\n", *(uint64_t*)&buf[ofst+16]);
              printf("Sym4 %lX\n", *(uint64_t*)&buf[ofst+24]);
              printf("Sym5 %lX\n", *(uint64_t*)&buf[ofst+32]);
              printf("Sym6 %lX\n", *(uint64_t*)&buf[ofst+40]);
              printf("Sym7 %lX\n", *(uint64_t*)&buf[ofst+48]);

              uint64_t sym4 = *(uint64_t*)&buf[ofst+40];

              sym4 = ((sym4 >> 0x11) * 8) + ((sym4 >> 0xc & 0x1f) * 8);
              uint32_t ofs = *(uint32_t*)&buf[ofst+0x28];
              printf("Sym44 %lX\n", sym4);
              printf("Sym45 %X\n", ofs);

              syms.push_back( *(uint64_t*)&buf[ofst+8]);
           }
           if(cell_type == 0x8) { //FloNum
              printf("Flo1 0x%llX\n", *(uint64_t*)&buf[ofst]);
              printf("Flo2 %le\n", *(double*)&buf[ofst+8]);
           }
#endif
           ofst += cell_size;
       }
 
   }
   strtab = ofst;
   ofst += nstrings;
   if(ofst + 8 > sz)
       bad("string table runs past the end of the file; truncated?");
 
   //Some context files (e.g. version 0x259 .pce) have a zero word before
   //the code array
   if(*(uint64_t*)&buf[ofst] == 0)
      ofst += 8;
   arytab = ofst;

   //--names labels (read first: the header parsing below uses them)
   {
      if(args::get(names_file) != ""){
         FILE *nf = fopen(args::get(names_file).c_str(), "r");
         char line[1024];
         while(nf && fgets(line, sizeof(line), nf)){
            unsigned long idx; char nm[1000];
            if(sscanf(line, "%lx %999s", &idx, nm) == 2)
               func_names[idx] = nm;
         }
         if(nf) fclose(nf);
      }
   }
   //Function starts, argument names and closure nesting (for SKILL++ files)
   {
      auto sym_str = [](uint64_t w) -> string {
         if(!w || (w & 1)) return "";
         w &= ~0x7ul;
         if(pgmap.find(PAGE(w)) == pgmap.end() || typmap[PAGE(w)] != SYM_TYPE) return "";
         uint8_t *obj = (uint8_t*)(pgmap[PAGE(w)] + OFS(w));
         uint64_t o = *(uint64_t*)&obj[8] - orig_strtab + strtab;
         return string((char*)&buf[o]);
      };
      auto word = [&](uint64_t i){ return *(uint64_t*)&buf[arytab + i*8]; };
      vector<uint64_t> starts;
      uint64_t acc = 0;
      int lead_eq = 0;
      for(size_t k=0; k < funcs.size(); k++){
         starts.push_back(acc);
         cell_to_start[func_addrs[k]] = acc;
         uint32_t n = funcs[k].m_args;
         //no name word if exactly n symbols lead the code
         uint32_t lead = 0;
         while(lead < funcs[k].m_len && sym_str(word(acc+lead)) != "") lead++;
         if(lead == n) lead_eq++;
         acc += funcs[k].m_len;
      }
      g_nameless = lead_eq * 2 > (int)funcs.size();
      printf("SKILL++ nameless functions: %s (%d of %lu)\n", g_nameless ? "yes" : "no", lead_eq, funcs.size());
      for(size_t k=0; k < funcs.size(); k++){
         uint64_t s0 = starts[k] + (g_nameless ? 0 : 1);
         //some contexts put a stray word (the previous function's last
         //literal) before a method's name word: the name is then word 1
         if(!g_nameless && s0 < starts[k] + funcs[k].m_len){
            auto lead = [&](uint64_t i){ uint32_t c = 0;
               while(i + c < starts[k] + funcs[k].m_len && sym_str(word(i + c)) != "") c++;
               return c; };
            //"/* (Class) */ generic" (a method) or "/* generic */ name"
            bool method_name = sym_str(word(s0)).rfind("/* ", 0) == 0 &&
                               sym_str(word(s0 - 1)).rfind("/* ", 0) != 0;
            //a closure: its name word (the function object) is word 1
            bool closure = funcs[k].m_args && lead(s0) < funcs[k].m_args &&
                           sym_str(word(s0)) == "" && lead(s0 + 1) >= funcs[k].m_args;
            //a global function: word 1 is its own name (from --names)
            auto nm = func_names.find(starts[k]);
            bool own_name = nm != func_names.end() && sym_str(word(s0)) == nm->second &&
                            sym_str(word(s0 - 1)) != nm->second;
            if(method_name || closure || own_name){
               s0++;
               g_shifted.insert(starts[k]);
            }
         }
         uint32_t n = funcs[k].m_args;
         uint64_t end = starts[k] + funcs[k].m_len;
         vector<string> a, proto;
         //(with a name word first, the same header follows it)
         if(true){
            //Parameter header: all parameter symbols (the frame slots), then
            //for @optional/@key an ICall 0x6B marker, the keyword symbols
            //(?name, @key only), and (optional+key count + 1) default words
            uint64_t i = s0;
            while(i < end && sym_str(word(i)) != "") a.push_back(sym_str(word(i++)));
            //a slot named by the nil or t symbol can't be written as a
            //parameter: give it a placeholder name (references follow it)
            for(size_t q=0; q < a.size(); q++)
               if(a[q] == "nil" || a[q] == "t")
                  a[q] = "_param" + to_string(q+1);
            uint64_t body = s0 + n;
            for(uint32_t j=0; j < n && j < a.size(); j++) proto.push_back(a[j]);
            uint64_t op = i < end ? word(i) : 0;
            bool spec = (op & 1) && codeTypes[((op & 0xff) & 0xbf)>>1] == 0x2 && ((op >> 8) & 0xff) == 0x6B;
            if(spec && a.size() > n){
               uint64_t j = i + 1;
               vector<string> keys;
               while(j < end && sym_str(word(j)).size() && sym_str(word(j))[0] == '?')
                  keys.push_back(sym_str(word(j++)));
               uint32_t extra = a.size() - n;
               uint32_t nopt = keys.size() ? keys.size() : extra;
               uint64_t defs = j;              //one default per optional/key parameter, then one more
               proto.push_back(keys.size() ? "@key" : "@optional");
               for(uint32_t q=0; q < nopt; q++){
                  string pn = a[n+q];
                  uint64_t dw = word(defs + q);
                  string dv = !dw ? "nil" : sym_str(dw);
                  if(dv == "" && dw){
                     //a literal default (fixnum 4n+1, string, float, list): as data
                     dv = quoted_text(dw, 0);
                     if(dv == "#<core>") dv = "";
                     else if(dv.size() && dv[0] == '(') dv = "'" + dv;
                  }
                  if(dv == "unbound" || dv == "")
                     proto.push_back(pn);
                  else
                     proto.push_back("(" + pn + " " + dv + ")");
               }
               if(keys.size() && extra > keys.size()){
                  proto.push_back("@rest");
                  for(uint32_t q=keys.size(); q < extra; q++) proto.push_back(a[n+q]);
               }
               body = j + nopt + 1;
               //the defaults prologue starts with an Inline Literal header
               //(u8 = number of optional/key parameters): skip it
               if(body < end && (word(body) & 1) && ((word(body) & 0xff) & 0xbf) == 0x1)
                  body++;
            } else if(a.size() > n){
               //@rest without other optional parameters: the rest symbol(s),
               //literal word(s), then the prologue's Inline Literal header.
               //Otherwise the extra symbols are code (quoted symbols).
               uint64_t j = i;
               while(j < end && !(word(j) & 1)) j++;
               if(j > i && j < end && ((word(j) & 0xff) & 0xbf) == 0x1){
                  proto.push_back("@rest");
                  for(uint32_t q=n; q < a.size(); q++) proto.push_back(a[q]);
                  body = j + 1;
               } else
                  a.resize(n);
            }
            func_body[starts[k]] = body;
         } else {
            for(uint32_t j=0; j < n; j++)
               a.push_back(sym_str(word(s0+j)));
            proto = a;
            func_body[starts[k]] = s0 + n;
         }
         func_args[starts[k]] = a;
         func_proto[starts[k]] = proto;
         //closures created by this function
         for(uint64_t i=func_body[starts[k]]; i < end; i++){
            uint64_t op = word(i);
            if(!(op & 1)) continue;
            uint8_t c = (op & 0xff) & 0xbf;
            if(codeTypes[c>>1] != 0x1F) continue;
            uint64_t t = word(i + (uint32_t)(op >> 16)) & ~0x7ul;
            if(cell_to_start.count(t) && cell_to_start[t] != starts[k])
               func_parent[cell_to_start[t]] = starts[k];
         }
      }
      //Functions referenced only as literals (lambdas passed as values,
      //literal tables after the code) belong to the function whose code
      //holds the reference
      for(size_t k=0; k < funcs.size(); k++){
         for(uint64_t i=func_body[starts[k]]; i < starts[k]+funcs[k].m_len; i++){
            uint64_t w = word(i);
            if(w & 1) continue;
            uint64_t t = w & ~0x7ul;
            if(cell_to_start.count(t) && cell_to_start[t] != starts[k] && !func_parent.count(cell_to_start[t]))
               func_parent[cell_to_start[t]] = starts[k];
         }
      }
      //no cycles: drop any parent link that loops back
      for(auto &pr : func_parent){
         uint64_t f = pr.second; int n = 0;
         while(func_parent.count(f) && n++ < 64){ if(f == pr.first) break; f = func_parent[f]; }
         if(f == pr.first){ func_parent.erase(pr.first); break; }
      }
      g_lambda_prefix = args::get(lambda_prefix);
   }

#if 1
   printf("Funcs\n");
   uint64_t accum=0;
   int failed=0;
   int nfuncs=args::get(max_funcs);
   for(auto it = funcs.begin(); it!=funcs.end(); it++){
      uint64_t tofst = ofst+accum*8;
      bool selected = true;
      if(args::get(func_index) != ""){
         uint64_t want = strtoull(args::get(func_index).c_str(), 0, 16);
         selected = accum == want;
         for(uint64_t f = accum; !selected && recursive && func_parent.count(f); ){
            f = func_parent[f];
            selected = f == want;
         }
      }
      if(!selected){
         accum += (*it).m_len;
         continue;
      }
      //Decode each function in a child process: the decoder can corrupt its
      //own state on code it doesn't understand, and this way that only costs
      //the one function. (A single -f function runs in-process.)
      fflush(stdout);
      fflush(stderr);
      bool in_process = args::get(func_name) != "" || (args::get(func_index) != "" && !recursive);
      pid_t pid = in_process ? 0 : fork();
      if(pid == 0){
         name = 0;
         int rc = 0;
         try {
            dump_func(tofst,*it, args::get(func_name));
         } catch(const DecodeError &e) {
            fflush(stdout);
            fprintf(stderr, "skipped function at 0x%lx (%s): %s\n", (unsigned long)((tofst-arytab)/8),
                    name ? name->m_atom.c_str() : "?", e.what());
            rc = 2;
         }
         fflush(stdout);
         fflush(stderr);
         if(!in_process)
            _exit(rc);
      } else {
         int status = 0;
         waitpid(pid, &status, 0);
         if(WIFSIGNALED(status)){
            fprintf(stderr, "crashed on function at 0x%lx (signal %d)\n",
                    (unsigned long)((tofst-arytab)/8), WTERMSIG(status));
            failed++;
         } else if(WEXITSTATUS(status) != 0)
            failed++;
      }
      accum += (*it).m_len;
      nfuncs--;
      if(!nfuncs)
        break;
   }
   fprintf(stderr, "%lu functions, %d skipped\n", (unsigned long)funcs.size(), failed);
   exit(0);
#endif

   printf("S : %s\n", &buf[strtab+0x2a]); 


   printf("Strings : 0x%lx\n", strings.size()); 
   printf("Arrays at 0x%lx\n", arytab);
exit(0);
   for(auto it=lists.begin(); it!=lists.end(); it++){
      print_obj(*it);
      printf("\n");
   }



   exit(0);

   for(auto it=strings.begin(); it!=strings.end(); it++){
      printf("%s\n", &buf[*it - orig_strtab + strtab]);
   }
   for(auto it=syms.begin(); it!=syms.end(); it++){
      printf("%s\n", &buf[*it - orig_strtab + strtab]);
   }

}
