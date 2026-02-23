/*
 * redirect_recursion.cpp — LLVM pass to redirect self-recursive calls to a stub.
 *
 * This solves the compositional symex problem for self-recursive functions:
 * we want the harness to call the REAL function, but recursive calls INSIDE
 * that function should hit a stub. llvm-link --override can't do this because
 * it replaces the entire definition. This pass surgically rewrites only the
 * self-recursive call sites.
 *
 * Usage (LLVM 11, legacy pass manager):
 *   clang++-11 -shared -fPIC -o redirect_recursion.so redirect_recursion.cpp \
 *       $(llvm-config-11 --cxxflags --ldflags --libs core)
 *   opt-11 -load=./redirect_recursion.so \
 *       -redirect-recursion -rr-spec=statement:__self_stub_statement \
 *       input.bc -o output.bc
 *
 * Multiple functions can be redirected in one invocation:
 *   opt-11 -load=./redirect_recursion.so \
 *       -redirect-recursion \
 *       -rr-spec=statement:__self_stub_statement \
 *       -rr-spec=expr:__self_stub_expr \
 *       input.bc -o output.bc
 *
 * The stub function must be provided at link time (e.g. compile the existing
 * stub .c with -Dstatement=__self_stub_statement to reuse the same source).
 */

#include "llvm/IR/Function.h"
#include "llvm/IR/Instructions.h"
#include "llvm/IR/Module.h"
#include "llvm/Pass.h"
#include "llvm/Support/CommandLine.h"
#include "llvm/Support/raw_ostream.h"

using namespace llvm;

static cl::list<std::string> RedirectSpecs(
    "rr-spec",
    cl::desc("Redirect self-recursive calls: func:stub_name"),
    cl::ZeroOrMore);

namespace {

struct RedirectRecursion : public ModulePass {
    static char ID;
    RedirectRecursion() : ModulePass(ID) {}

    bool runOnModule(Module &M) override {
        bool Changed = false;

        for (const auto &Spec : RedirectSpecs) {
            auto Pos = Spec.find(':');
            if (Pos == std::string::npos) {
                errs() << "redirect-recursion: expected 'func:stub', got '"
                       << Spec << "'\n";
                continue;
            }

            StringRef FuncName = StringRef(Spec).substr(0, Pos);
            StringRef StubName = StringRef(Spec).substr(Pos + 1);

            Function *F = M.getFunction(FuncName);
            if (!F || F->isDeclaration()) {
                errs() << "redirect-recursion: function '" << FuncName
                       << "' not found or is a declaration\n";
                continue;
            }

            /* Create (or find) a declaration for the stub with the same type */
            FunctionCallee StubCallee =
                M.getOrInsertFunction(StubName, F->getFunctionType());
            Function *Stub = dyn_cast<Function>(StubCallee.getCallee());
            if (!Stub) {
                errs() << "redirect-recursion: could not create stub '"
                       << StubName << "'\n";
                continue;
            }

            /* Walk every instruction in F, rewrite self-calls to call Stub */
            unsigned Count = 0;
            for (auto &BB : *F) {
                for (auto &I : BB) {
                    if (auto *CI = dyn_cast<CallInst>(&I)) {
                        if (CI->getCalledFunction() == F) {
                            CI->setCalledFunction(Stub);
                            Count++;
                            Changed = true;
                        }
                    }
                }
            }

            errs() << "redirect-recursion: " << FuncName << " -> " << StubName
                   << " (" << Count << " call sites rewritten)\n";
        }

        return Changed;
    }
};

} // anonymous namespace

char RedirectRecursion::ID = 0;
static RegisterPass<RedirectRecursion> X(
    "redirect-recursion",
    "Redirect self-recursive calls to stub functions",
    false,  /* Only looks at CFG */
    false); /* Analysis pass */
