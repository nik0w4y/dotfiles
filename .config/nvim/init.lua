-- Keys: press space and wait, a list of what is possible appears.
vim.g.mapleader = " "

---------------------
---- OPTIONS ----
---------------------
vim.o.number = true
vim.o.cursorline = true
vim.o.cursorlineopt = "number"
-- numbers start at the edge like the ~, signs are shown on the number itself
vim.o.signcolumn = "number"
vim.o.numberwidth = 1
vim.o.expandtab = true
vim.o.shiftwidth = 4
vim.o.tabstop = 4
vim.o.ignorecase = true
vim.o.smartcase = true
vim.o.undofile = true
vim.o.scrolloff = 6
vim.o.splitright = true
vim.o.splitbelow = true
vim.o.showmode = false
vim.o.confirm = true
vim.o.updatetime = 300
vim.o.winborder = "rounded"
vim.o.pumborder = "rounded"
vim.o.pumheight = 12
vim.o.clipboard = "unnamedplus" -- y and p use the normal clipboard
vim.cmd.colorscheme("terminal")

---------------------
---- PLUGINS ----
---------------------
-- Built-in plugin manager, :packupdate updates them.
local ok, err = pcall(vim.pack.add, {
    "https://github.com/nvim-mini/mini.nvim",
    "https://github.com/neovim/nvim-lspconfig",
    "https://github.com/nvim-treesitter/nvim-treesitter",
    "https://github.com/mfussenegger/nvim-dap",
    "https://github.com/igorlfs/nvim-dap-view",
}, { confirm = false })
if not ok then
    vim.notify("Plugins missing, is git installed?\n" .. err, vim.log.levels.WARN)
    return
end

local map = function(mode, keys, action, desc)
    vim.keymap.set(mode, keys, action, { desc = desc })
end

---------------------
---- EDITOR ----
---------------------
require("mini.icons").setup()
require("mini.statusline").setup()
require("mini.tabline").setup() -- open files at the top
require("mini.pairs").setup()   -- closes brackets and quotes
if vim.fn.executable("git") == 1 then require("mini.git").setup() end
require("mini.diff").setup({ view = { style = "number" } })
require("mini.completion").setup()
require("mini.extra").setup()
require("mini.pick").setup()
vim.ui.select = MiniPick.ui_select

-- completion list: Tab and Shift+Tab choose, Enter accepts
local multi = require("mini.keymap").map_multistep
multi("i", "<Tab>", { "pmenu_next" })
multi("i", "<S-Tab>", { "pmenu_prev" })
multi("i", "<CR>", { "pmenu_accept", "minipairs_cr" })
multi("i", "<BS>", { "minipairs_bs" })

local clue = require("mini.clue")
clue.setup({
    triggers = {
        { mode = "n", keys = "<Leader>" }, { mode = "x", keys = "<Leader>" },
        { mode = "n", keys = "g" },        { mode = "x", keys = "g" },
        { mode = "n", keys = "<C-w>" },    { mode = "n", keys = "z" },
    },
    clues = { clue.gen_clues.g(), clue.gen_clues.windows(), clue.gen_clues.z() },
    window = { delay = 300, config = { width = "auto" } },
})

map("n", "<Leader>f", "<Cmd>Pick files<CR>", "Find file")
map("n", "<Leader>/", "<Cmd>Pick grep_live<CR>", "Search in all files")
map("n", "<Leader>b", "<Cmd>Pick buffers<CR>", "Open files")
map("n", "<Leader>o", "<Cmd>Pick oldfiles<CR>", "Recent files")
map("n", "<Leader>h", "<Cmd>Pick help<CR>", "Help")
map("n", "<Leader>g", function() MiniDiff.toggle_overlay(0) end, "Git changes in this file")
map("n", "<Leader>w", "<Cmd>write<CR>", "Save")
map("n", "<Leader>x", "<Cmd>bdelete<CR>", "Close file")
map("n", "<Tab>", "<Cmd>bnext<CR>", "Next file")
map("n", "<S-Tab>", "<Cmd>bprevious<CR>", "Previous file")
map("n", "<Esc>", "<Cmd>nohlsearch<CR>", "Clear search")

-- terminal at the bottom, the same one every time
local term
map("n", "<Leader>t", function()
    local win = term and vim.fn.bufwinid(term) or -1
    if win ~= -1 then return vim.api.nvim_win_close(win, false) end
    vim.cmd("botright 14split")
    if term and vim.api.nvim_buf_is_valid(term) then
        vim.api.nvim_win_set_buf(0, term)
    else
        vim.cmd.terminal()
        term = vim.api.nvim_get_current_buf()
        vim.bo[term].buflisted = false
    end
    vim.cmd.startinsert()
end, "Terminal")
map("t", "<Esc><Esc>", "<C-\\><C-n>", "Leave terminal")

---------------------
---- LANGUAGES ----
---------------------
-- Every server starts by itself as soon as its program is installed.
for server, program in pairs({
    lua_ls = "lua-language-server",
    pyright = "pyright-langserver",
    ruff = "ruff",
    bashls = "bash-language-server",
    clangd = "clangd",
    rust_analyzer = "rust-analyzer",
    gopls = "gopls",
    ts_ls = "typescript-language-server",
    html = "vscode-html-language-server",
    cssls = "vscode-css-language-server",
    jsonls = "vscode-json-language-server",
    yamlls = "yaml-language-server",
}) do
    if vim.fn.executable(program) == 1 then vim.lsp.enable(server) end
end

vim.lsp.config("*", { capabilities = MiniCompletion.get_lsp_capabilities() })
vim.lsp.config("lua_ls", {
    settings = {
        Lua = {
            runtime = { version = "LuaJIT" },
            -- knows the functions of nvim and hyprland
            workspace = { library = { vim.env.VIMRUNTIME .. "/lua", "/usr/share/hypr/stubs" } },
        },
    },
})

vim.diagnostic.config({
    virtual_text = true,
    severity_sort = true,
    signs = {
        text = { "", "", "", "" },
        numhl = { "DiagnosticError", "DiagnosticWarn", "DiagnosticInfo", "DiagnosticHint" },
    },
})

map("n", "gd", vim.lsp.buf.definition, "Go to definition")
map("n", "gr", "<Cmd>Pick lsp scope='references'<CR>", "Where it is used")
map("n", "<Leader>r", vim.lsp.buf.rename, "Rename")
map({ "n", "x" }, "<Leader>a", vim.lsp.buf.code_action, "Fixes and actions")
map({ "n", "x" }, "<Leader>=", vim.lsp.buf.format, "Format")
map("n", "<Leader>s", "<Cmd>Pick lsp scope='document_symbol'<CR>", "Functions in this file")
map("n", "<Leader>e", vim.diagnostic.open_float, "Show error")
map("n", "<Leader>d", "<Cmd>Pick diagnostic<CR>", "All errors")
-- nvim's own gr* keys would make gr wait
for _, keys in ipairs({ "gra", "gri", "grn", "grr", "grt", "grx" }) do
    pcall(vim.keymap.del, "n", keys)
end
pcall(vim.keymap.del, "x", "gra")

-- underlines the other uses of the word under the cursor
vim.api.nvim_create_autocmd("LspAttach", {
    callback = function(ev)
        local client = vim.lsp.get_client_by_id(ev.data.client_id)
        if not client or not client:supports_method("textDocument/documentHighlight") then return end
        local group = vim.api.nvim_create_augroup("references" .. ev.buf, {})
        vim.api.nvim_create_autocmd("CursorHold",
            { group = group, buffer = ev.buf, callback = vim.lsp.buf.document_highlight })
        vim.api.nvim_create_autocmd({ "CursorMoved", "InsertEnter" },
            { group = group, buffer = ev.buf, callback = vim.lsp.buf.clear_references })
    end,
})

-- exact highlighting, new languages need tree-sitter-cli and gcc
if vim.fn.executable("tree-sitter") == 1 and vim.fn.executable("cc") == 1 then
    require("nvim-treesitter").install({
        "bash", "cpp", "css", "go", "html", "javascript", "json", "python",
        "rust", "toml", "tsx", "typescript", "yaml",
    })
end
vim.api.nvim_create_autocmd("FileType", {
    callback = function(ev) pcall(vim.treesitter.start, ev.buf) end,
})

---------------------
---- DEBUGGER ----
---------------------
local dap = require("dap")
require("dap-view").setup({ auto_toggle = true, winbar = { default_section = "scopes" } })

dap.adapters.python = { type = "executable", command = "python3", args = { "-m", "debugpy.adapter" } }
dap.configurations.python = {
    { type = "python", request = "launch", name = "This file", program = "${file}", console = "integratedTerminal" },
}
dap.adapters.gdb = { type = "executable", command = "gdb", args = { "--interpreter=dap", "--quiet" } }
dap.configurations.c = {
    {
        type = "gdb", request = "launch", name = "Program", cwd = "${workspaceFolder}",
        program = function() return vim.fn.input("Program: ", vim.fn.getcwd() .. "/", "file") end,
    },
}
dap.configurations.cpp = dap.configurations.c
dap.configurations.rust = dap.configurations.c

vim.fn.sign_define("DapBreakpoint", { text = "●", texthl = "DiagnosticError" })
vim.fn.sign_define("DapStopped", { text = "▶", texthl = "DebugStopped" })

map("n", "<F5>", dap.continue, "Debug: start or continue")
map("n", "<S-F5>", dap.terminate, "Debug: stop")
map("n", "<F17>", dap.terminate, "Debug: stop")
map("n", "<F9>", dap.toggle_breakpoint, "Debug: breakpoint")
map("n", "<F10>", dap.step_over, "Debug: next line")
map("n", "<F11>", dap.step_into, "Debug: into the function")
map("n", "<F12>", dap.step_out, "Debug: out of the function")
