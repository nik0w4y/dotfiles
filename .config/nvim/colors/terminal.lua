-- Only the 16 colours of the terminal and no background, so that nvim looks like
-- the terminal around it and stays transparent.
vim.cmd("highlight clear")
vim.g.colors_name = "terminal"
vim.o.termguicolors = false

local red, green, yellow, blue, magenta, cyan, grey = 1, 2, 3, 4, 5, 6, 8

local groups = {
    -- editor
    Normal       = {},
    NormalFloat  = {},
    FloatBorder  = { fg = grey },
    FloatTitle   = { bold = true },
    WinSeparator = { fg = grey },
    LineNr       = { fg = grey },
    CursorLineNr = { bold = true },
    CursorLine   = {},
    SignColumn   = {},
    ColorColumn  = {},
    Folded       = { fg = grey },
    NonText      = { fg = grey },
    Whitespace   = { fg = grey },
    EndOfBuffer  = { fg = grey },
    Visual       = { fg = 0, bg = 7 },
    Search       = { fg = 0, bg = yellow },
    CurSearch    = { fg = 0, bg = yellow, bold = true },
    IncSearch    = { link = "CurSearch" },
    MatchParen   = { bold = true, underline = true },
    Directory    = { fg = blue },
    Title        = { fg = blue, bold = true },
    Question     = { fg = green },
    MoreMsg      = { fg = green },
    ModeMsg      = { bold = true },
    ErrorMsg     = { fg = red },
    WarningMsg   = { fg = yellow },
    StatusLine   = {},
    StatusLineNC = { fg = grey },
    TabLine      = { fg = grey },
    TabLineSel   = { bold = true },
    TabLineFill  = {},
    WinBar       = { bold = true },
    WinBarNC     = { fg = grey },
    QuickFixLine = { bold = true },

    -- completion
    Pmenu         = {},
    PmenuSel      = { fg = 15, bg = blue },
    PmenuBorder   = { fg = grey },
    PmenuSbar     = {},
    PmenuThumb    = { bg = grey },
    PmenuMatch    = { fg = blue, bold = true },
    PmenuMatchSel = { fg = 15, bg = blue, bold = true },
    PmenuKind     = { fg = cyan },
    PmenuExtra    = { fg = grey },

    -- code
    Comment    = { fg = grey, italic = true },
    String     = { fg = green },
    Character  = { fg = green },
    Constant   = { fg = yellow },
    Number     = { fg = yellow },
    Boolean    = { fg = yellow },
    Identifier = {},
    Function   = { fg = blue },
    Statement  = { fg = magenta },
    Keyword    = { fg = magenta },
    Operator   = {},
    PreProc    = { fg = magenta },
    Type       = { fg = cyan },
    Special    = { fg = cyan },
    Delimiter  = {},
    Tag        = { fg = blue },
    Underlined = { underline = true },
    Todo       = { fg = yellow, bold = true },
    Error      = { fg = red },
    ["@variable"]           = {},
    ["@variable.builtin"]   = { fg = red },
    ["@variable.parameter"] = {},
    ["@constructor"]        = { fg = cyan },
    ["@module"]             = {},
    ["@attribute"]          = { fg = yellow },
    ["@tag.attribute"]      = { fg = yellow },
    ["@tag.delimiter"]      = { fg = grey },

    -- diagnostics, references
    DiagnosticError = { fg = red },
    DiagnosticWarn  = { fg = yellow },
    DiagnosticInfo  = { fg = blue },
    DiagnosticHint  = { fg = cyan },
    DiagnosticOk    = { fg = green },
    DiagnosticUnderlineError = { underline = true },
    DiagnosticUnderlineWarn  = { underline = true },
    DiagnosticUnderlineInfo  = {},
    DiagnosticUnderlineHint  = {},
    DiagnosticUnnecessary    = { fg = grey },
    LspReferenceText         = { underline = true },
    LspReferenceRead         = { underline = true },
    LspReferenceWrite        = { underline = true },
    LspInlayHint             = { fg = grey },
    LspSignatureActiveParameter = { bold = true, underline = true },

    -- git
    Added      = { fg = green },
    Changed    = { fg = yellow },
    Removed    = { fg = red },
    DiffAdd    = { fg = green },
    DiffChange = { fg = yellow },
    DiffDelete = { fg = red },
    DiffText   = { fg = yellow, bold = true, underline = true },

    -- debugger
    DebugStopped = { fg = green, bold = true },

    -- mini.nvim
    MiniStatuslineModeNormal  = { bold = true },
    MiniStatuslineModeInsert  = { fg = green, bold = true },
    MiniStatuslineModeVisual  = { fg = magenta, bold = true },
    MiniStatuslineModeReplace = { fg = red, bold = true },
    MiniStatuslineModeCommand = { fg = yellow, bold = true },
    MiniStatuslineModeOther   = { fg = cyan, bold = true },
    MiniStatuslineDevinfo     = { fg = grey },
    MiniStatuslineFilename    = {},
    MiniStatuslineFileinfo    = { fg = grey },
    MiniStatuslineInactive    = { fg = grey },
    MiniPickMatchCurrent      = { fg = 15, bg = blue },
    MiniPickMatchRanges       = { fg = blue, bold = true },
    MiniPickPrompt            = { bold = true },
}

for name, c in pairs(groups) do
    if c.link then
        vim.api.nvim_set_hl(0, name, { link = c.link })
    else
        vim.api.nvim_set_hl(0, name, {
            ctermfg = c.fg,
            ctermbg = c.bg,
            cterm = {
                bold = c.bold,
                italic = c.italic,
                underline = c.underline,
                reverse = c.reverse,
            },
        })
    end
end

-- icons
for name, color in pairs({
    Azure = blue, Blue = blue, Cyan = cyan, Green = green, Grey = grey,
    Orange = yellow, Purple = magenta, Red = red, Yellow = yellow,
}) do
    vim.api.nvim_set_hl(0, "MiniIcons" .. name, { ctermfg = color })
end
