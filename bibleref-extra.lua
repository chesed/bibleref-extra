-- bibleref-extra.lua
-- ---------------------------------------------------------------------------
-- Offline hyperlink / tooltip engine for bibleref-extra (v2).
--
-- Responsibilities (data only -- all *rendering* stays in TeX):
--   * parse a raw reference string (standard book or Qumran shelf mark)
--   * build a provider URL (logos | biblia | biblegateway)
--   * look up verse text in the offline cache (bibleref-verses.json)
--   * emit  \def\brx@url{...}  and  \def\brx@tip{...}  for the TeX layer
--
-- Hard constraints honoured here:
--   * NO network access. Everything is local / in-memory.
--   * Deterministic. Same input -> same output, every run.
-- ---------------------------------------------------------------------------

brx = {}  -- global, so \directlua{...} calls from TeX can use it

brx.provider    = "logos"
brx.translation = "ESV"
brx.tooltip     = true
brx.links       = true
brx.hidelinks   = true
brx.cache       = {}

-- ===========================================================================
-- Book tables: SBL abbreviation + full name.
-- The abbreviation set mirrors bibleref-sbl.sty (\setindexbooktitle); the
-- EXTRA list covers the books bibleref-extra itself registers (1Clem, 1En, ...)
-- plus a few common patristic / Second Temple marks so URLs and fallback
-- labels still read sensibly for them.
-- ===========================================================================
local BOOKS = {
  { "Gen", "Genesis" },
  { "Exod", "Exodus" },
  { "Lev", "Leviticus" },
  { "Num", "Numbers" },
  { "Deut", "Deuteronomy" },
  { "Josh", "Joshua" },
  { "Judg", "Judges" },
  { "Ruth", "Ruth" },
  { "1Sam", "1 Samuel" },
  { "2Sam", "2 Samuel" },
  { "1Kgs", "1 Kings" },
  { "2Kgs", "2 Kings" },
  { "1Chr", "1 Chronicles" },
  { "2Chr", "2 Chronicles" },
  { "Ezra", "Ezra" },
  { "Neh", "Nehemiah" },
  { "Tob", "Tobit" },
  { "Jdt", "Judith" },
  { "Esth", "Esther" },
  { "Job", "Job" },
  { "Ps", "Psalms" },
  { "Prov", "Proverbs" },
  { "Eccles", "Ecclesiastes" },
  { "Song", "Song of Songs" },
  { "Isa", "Isaiah" },
  { "Jer", "Jeremiah" },
  { "Lam", "Lamentations" },
  { "Ezek", "Ezekiel" },
  { "Dan", "Daniel" },
  { "Hos", "Hosea" },
  { "Joel", "Joel" },
  { "Amos", "Amos" },
  { "Obad", "Obadiah" },
  { "Jonah", "Jonah" },
  { "Mic", "Micah" },
  { "Nah", "Nahum" },
  { "Hab", "Habakkuk" },
  { "Zeph", "Zephaniah" },
  { "Hag", "Haggai" },
  { "Zech", "Zechariah" },
  { "Mal", "Malachi" },
  { "Wis", "Wisdom" },
  { "Sir", "Sirach" },
  { "Bar", "Baruch" },
  { "1Macc", "1 Maccabees" },
  { "2Macc", "2 Maccabees" },
  { "Matt", "Matthew" },
  { "Mark", "Mark" },
  { "Luke", "Luke" },
  { "John", "John" },
  { "Acts", "Acts" },
  { "Rom", "Romans" },
  { "1Cor", "1 Corinthians" },
  { "2Cor", "2 Corinthians" },
  { "Gal", "Galatians" },
  { "Eph", "Ephesians" },
  { "Phil", "Philippians" },
  { "Col", "Colossians" },
  { "1Thess", "1 Thessalonians" },
  { "2Thess", "2 Thessalonians" },
  { "1Tim", "1 Timothy" },
  { "2Tim", "2 Timothy" },
  { "Titus", "Titus" },
  { "Phlm", "Philemon" },
  { "Heb", "Hebrews" },
  { "Jas", "James" },
  { "1Pet", "1 Peter" },
  { "2Pet", "2 Peter" },
  { "1John", "1 John" },
  { "2John", "2 John" },
  { "3John", "3 John" },
  { "Jude", "Jude" },
  { "Rev", "Revelation" },
}

local EXTRA = {
  { "1Clem", "1 Clement" },
  { "2Clem", "2 Clement" },
  { "1En", "1 Enoch" },
  { "Jub", "Jubilees" },
}

local abbr_of = {}     -- normalised abbr  -> SBL abbreviation (canonical case)
local full_of = {}     -- normalised abbr  -> full book name
for _, list in ipairs({ BOOKS, EXTRA }) do
  for _, b in ipairs(list) do
    local k = b[1]:lower():gsub("[%.%s]", "")
    abbr_of[k] = b[1]
    full_of[k] = b[2]
  end
end
local abbr_by_full = {}  -- normalised full name -> SBL abbreviation
for k, a in pairs(abbr_of) do
  abbr_by_full[full_of[k]:lower():gsub("[%.%s]", "")] = a
end

-- Logos-specific book codes where they differ from the SBL abbreviation.
-- ref.ly resolves both forms (verified live: Jn3.16 and John3.16 both land on
-- John 3:16), but the spec examples use the Logos code "Jn", so we emit that.
local LOGOS_OVERRIDES = {
  john = "Jn",
}

-- ===========================================================================
-- Small helpers
-- ===========================================================================

local function trim(s)
  s = s:gsub("^%s+", "")
  return s:gsub("%s+$", "")
end

-- Cache-key normaliser: keep only word characters and colons.
-- "Gen. 1:1", "gen 1:1", "GEN.1:1", "Genesis 1:1" all normalise the same
-- way as "Gen 1:1"; "1 Clem. 1:1" and "1Clem 1:1" both normalise to
-- "1clem11".  (The candidate-token logic in brx.get_tooltip covers the
-- remaining abbreviations-vs-full-names differences.)
local function norm_key(s)
  return s:lower():gsub("[^%w:]", "")
end

local function book_key(s)
  return s:lower():gsub("[^%w]", "")
end

-- Abbreviate a book token (full name or any spelling) to its SBL form.
-- Unknown books pass through (trailing dot stripped).
local function book_abbr(s)
  local k = book_key(s)
  if abbr_of[k] then return abbr_of[k] end
  if abbr_by_full[k] then return abbr_by_full[k] end
  return (s:gsub("%.+$", ""))
end

-- Expand a book token to its full name (for BibleGateway + fallback labels).
local function book_full(s)
  local k = book_key(s)
  if full_of[k] then return full_of[k] end
  local a = abbr_by_full[k]
  if a then return full_of[book_key(a)] end
  return (s:gsub("%.+$", ""))
end

-- Escape a string for safe inclusion inside a TeX  \def\name{...}  body.
-- Backslash must go first so the backslashes we introduce are not re-escaped.
-- (\% stays \% inside \href URLs; \& survives \pdfstringdef, etc.)
local function escape_tex(s)
  s = s:gsub("\\", "\\\\")
  s = s:gsub("%%", "\\%%")
  s = s:gsub("&", "\\&")
  s = s:gsub("#", "\\#")
  s = s:gsub("%$", "\\$")
  s = s:gsub("%^", "\\^")
  s = s:gsub("%_", "\\_")
  s = s:gsub("%{", "\\{")
  s = s:gsub("%}", "\\}")
  s = s:gsub("%~", "\\~")
  return s
end

-- Tooltip text sanitization: single clean line, no control bytes.
local function sanitize_tip(s)
  s = s:gsub("[%z\1-\31]", "")
  s = s:gsub("%s+", " ")
  return trim(s)
end

-- ===========================================================================
-- Minimal JSON reader (flat object of scalar values; enough for the cache).
-- Dependency-free and offline. It extracts every  "key": "value"  pair; the
-- nested  _meta  object's scalars may leak in as keys, but we only ever look
-- up verse-reference keys, so that is harmless.
-- ===========================================================================
local function read_json_object(str)
  local t = {}
  for k, v in str:gmatch('"([^"]+)"%s*:%s*"([^"]*)"') do
    t[k] = v
  end
  for k, v in str:gmatch('"([^"]+)"%s*:%s*(%d+%.?%d*)') do
    if t[k] == nil then t[k] = v end
  end
  for k, v in str:gmatch('"([^"]+)"%s*:%s*(true|false|null)') do
    if t[k] == nil then t[k] = v end
  end
  return t
end

-- ===========================================================================
-- Reference parsing
-- ===========================================================================
-- Qumran rule (must match the TeX side): starts with a digit and the shelf
-- part begins with a capital Q.  Standard rule:  <book> <chap>:<verse>
-- (verse may be a range) or  <book> <chap>; anything else is book-only.
local function parse_ref(raw)
  local s = trim(raw)
  if s:match("^%d") then
    local shelf = s:match("^%d+[Q][%d%w]*")
    if shelf then
      local col, line = s:sub(#shelf + 1):match("^%s*(%d+):(%d+)$")
      if col then
        return { kind = "qumran", shelf = shelf, col = col, line = line }
      end
      return { kind = "qumran", shelf = shelf, col = nil, line = nil }
    end
  end
  local book, ch, v1, v2 = s:match("^(.+)%s+(%d+):(%d+)%s*-%s*(%d+)$")
  if book then
    return { kind = "std", book = trim(book), ch = ch, verse = v1 .. "-" .. v2 }
  end
  local b2, c2, v = s:match("^(.+)%s+(%d+):(%d+)$")
  if b2 then
    return { kind = "std", book = trim(b2), ch = c2, verse = v }
  end
  local b3, c3 = s:match("^(.+)%s+(%d+)$")
  if b3 then
    return { kind = "std", book = trim(b3), ch = c3, verse = "" }
  end
  return { kind = "std", book = s, ch = "", verse = "" }
end

-- ===========================================================================
-- Carry-over book inheritance (\bref lists)
-- ===========================================================================
-- A list may carry the book name across ';' items (standard citation style):
--   \bref{Heb. 1:1; 3:1-6}  means  Heb. 1:1  and  Heb. 3:1-6.
-- The TeX layer splits on ';' and normalises each item through brx.inherit
-- BEFORE the Qumran test, the URL/tooltip computation, and the rendering,
-- so a bare item inherits the book (or Qumran shelf mark) of the nearest
-- preceding item and still keeps its own link + tooltip.
--
-- book_of(s): the leading run of whitespace-separated tokens up to the first
-- "reference token".  A reference token starts with a digit AND (contains a
-- ':' OR ends with ',' OR is all-digits and is the final token), so:
--   "1 Cor. 10:1-6"      -> "1 Cor."
--   "2 Peter 2, 3:16"    -> "2 Peter"
--   "Heb. 1:1-2, 2:1-4"  -> "Heb."
--   "1QS 1:1"            -> "1QS"
--   "1En 60:1-8"         -> "1En"
--   "Rev."               -> "Rev."
--   "3:1-6"              -> ""   (bare: the first token is a reference)
--   "2"                  -> ""   (bare: a whole-chapter reference)
local function book_of(s)
  local toks = {}
  for t in s:gmatch("%S+") do toks[#toks + 1] = t end
  local last = #toks
  local book = {}
  for i, t in ipairs(toks) do
    if t:match("^%d")
       and (t:match(":") ~= nil or t:match("[,]$") ~= nil
            or (t:match("^%d+$") ~= nil and i == last)) then
      break
    end
    book[#book + 1] = t
  end
  return table.concat(book, " ")
end

-- brx.inherit(raw): normalise one \bref list item into \brx@normitem (the
-- same \def idiom as brx.compute_link).  A bare item inherits brx.curbook
-- (the book of the nearest preceding item of the current list); an
-- item that carries its own book records it and passes through unchanged.
-- A bare item with no book to inherit is passed through as-is, so it still
-- fails to parse exactly as before (genuinely malformed citation).
function brx.inherit(raw)
  local s = trim(raw)
  local book = book_of(s)
  local out
  if book == "" then
    if brx.curbook and brx.curbook ~= "" then
      out = brx.curbook .. " " .. s
    else
      out = s
    end
  else
    brx.curbook = book
    out = s
  end
  tex.sprint("\\makeatletter\\def\\brx@normitem{" .. escape_tex(out) .. "}\\makeatother")
end

-- brx.begin_bref(): reset carry-over state at the start of each \bref.
function brx.begin_bref()
  brx.curbook = nil
end

-- ===========================================================================
-- URL construction
-- ===========================================================================
-- Logos (default):      https://ref.ly/<Book><Ch>.<Vs>?translation=<Trans>
--                        book in SBL abbreviation (spaces removed), except
--                        LOGOS_OVERRIDES where Logos uses a different code
--                        (John -> Jn; ref.ly resolves both, the spec's
--                        examples use the Logos code).
--                        Gen 1:1 -> Gen1.1 ; John 3:16-17 -> Jn3.16-17
-- Qumran (any provider): https://app.logos.com/search?q=<Shelf>+<Col>:<Line>
--                        (Biblia/BibleGateway do not host DSS shelf marks.)
-- Biblia:               https://biblia.com/bible/<trans-lower>/<Book><Ch>.<Vs>
--                        book name NOT remapped (spaces removed for URL safety)
-- BibleGateway:         https://www.biblegateway.com/passage/?search=<Full>+<Ch>%3A<Vs>&version=<Trans>
--                        book EXPANDED to full name, spaces -> +

function brx.make_url(raw, is_qumran)
  local ref   = parse_ref(raw)
  local prov  = brx.provider
  local trans = brx.translation
  if ref.kind == "qumran" then
    local q = ref.shelf
    if ref.col then q = q .. " " .. ref.col .. ":" .. ref.line end
    q = q:gsub(" ", "+")
    return "https://app.logos.com/search?q=" .. q
  end
  local ch, verse = ref.ch, ref.verse
  if prov == "logos" then
    local code = LOGOS_OVERRIDES[book_key(ref.book)] or book_abbr(ref.book)
    local path = (code:gsub(" ", ""))
    if ch ~= "" then
      path = path .. ch
      if verse ~= "" then path = path .. "." .. verse end
    end
    return "https://ref.ly/" .. path .. "?translation=" .. trans
  elseif prov == "biblia" then
    local path = (ref.book:gsub("%.+$", ""):gsub(" ", ""))
    if ch ~= "" then
      path = path .. ch
      if verse ~= "" then path = path .. "." .. verse end
    end
    return "https://biblia.com/bible/" .. trans:lower() .. "/" .. path
  elseif prov == "biblegateway" then
    local search = (book_full(ref.book):gsub(" ", "+"))
    if ch ~= "" then
      search = search .. "+" .. ch .. "%3A" .. verse
    end
    return "https://www.biblegateway.com/passage/?search=" .. search
           .. "&version=" .. trans
  end
  -- Unknown provider: safe no-op target.
  return "https://example.com"
end

-- ===========================================================================
-- Tooltip text
-- ===========================================================================
local function provider_label()
  local p = brx.provider
  if p == "logos" then return "Logos"
  elseif p == "biblia" then return "Biblia"
  elseif p == "biblegateway" then return "BibleGateway"
  end
  return p
end

function brx.get_tooltip(raw, is_qumran)
  local ref = parse_ref(raw)
  if ref.kind == "qumran" then
    local fullkey = ref.shelf
    if ref.col then fullkey = ref.shelf .. " " .. ref.col .. ":" .. ref.line end
    local text = brx.cache[norm_key(fullkey)]
    if (not text or text == "") and ref.col then
      text = brx.cache[norm_key(ref.shelf)]
    end
    if text and text ~= "" then
      return sanitize_tip(text)
    end
    -- Fallback: always useful, never fails.
    return string.format("[%s \226\128\148 Click to open in Logos]", fullkey)
  end

  -- Try the book token as written, then its SBL abbreviation, then its full
  -- name -- so a JSON key "1 Clem. 1:1" is found from the input "1Clem 1:1"
  -- and a key "Gen 1:1" from the input "Genesis 1:1".
  local seen, cands = {}, {}
  local function addc(tok)
    if not tok then return end
    local k = book_key(tok)
    if not seen[k] then
      seen[k] = true
      table.insert(cands, tok)
    end
  end
  addc(ref.book)
  addc(book_abbr(ref.book))
  addc(book_full(ref.book))

  for _, tok in ipairs(cands) do
    if ref.ch ~= "" then
      local t = brx.cache[norm_key(tok .. " " .. ref.ch .. ":" .. ref.verse)]
      if t and t ~= "" then return sanitize_tip(t) end
      t = brx.cache[norm_key(tok .. " " .. ref.ch)]
      if t and t ~= "" then return sanitize_tip(t) end
    else
      local t = brx.cache[norm_key(tok)]
      if t and t ~= "" then return sanitize_tip(t) end
    end
  end

  -- Fallback navigation label (always useful, never fails).
  local label = book_full(ref.book)
  if ref.ch ~= "" then label = label .. " " .. ref.ch .. ":" .. ref.verse end
  return string.format("[%s (%s) \226\128\148 Click to open in %s]",
                       label, brx.translation, provider_label())
end

-- ===========================================================================
-- TeX emission
-- ===========================================================================
-- \def\brx@url{...} / \def\brx@tip{...} : the sprinted text is read in body
-- catcodes, where @ is a symbol, hence the \makeatletter wrapper on both
-- sides.  escape_tex keeps the braces balanced for the \def.

function brx.compute_link(raw, is_qumran)
  local url = brx.make_url(raw, is_qumran)
  local tip = brx.get_tooltip(raw, is_qumran)
  tex.sprint("\\makeatletter\\def\\brx@url{" .. escape_tex(url) .. "}\\makeatother")
  tex.sprint("\\makeatletter\\def\\brx@tip{" .. escape_tex(tip) .. "}\\makeatother")
end

-- brx.wrap: spec §5.2 API (TeX layer uses \brx@apply, which mirrors this).
-- Mirrors \brx@apply: branches on brx.links / brx.tooltip / brx.hidelinks.
function brx.wrap(raw, is_qumran, rendered)
  local url = brx.make_url(raw, is_qumran)
  local tip = brx.get_tooltip(raw, is_qumran)
  if not brx.links then
    return rendered
  end
  local href = "\\href{" .. url .. "}" .. "{" .. rendered .. "}"
  if brx.tooltip and brx.hidelinks then
    return "{" .. "\\hypersetup{hidelinks}"
           .. "\\pdftooltip{" .. href .. "}{" .. tip .. "}"
  elseif brx.tooltip then
    return "\\pdftooltip{" .. href .. "}{" .. tip .. "}"
  elseif brx.hidelinks then
    return "{" .. "\\hypersetup{hidelinks}" .. href
  end
  return href
end

-- ===========================================================================
-- Initialisation (called from the .sty after options are read, and again by
-- \brxsetup after every runtime option change)
-- ===========================================================================

-- Resolve the offline verse cache without any TeX-side file lookup.
-- 1) kpsewhich (the kpathsea CLI, same search as the .sty itself:
--    current directory first, then the texmf trees) -- a local binary,
--    no network;
-- 2) a plain local file (covers sandboxes where io.popen is unavailable);
-- 3) nil -- the engine then always uses its fallback tooltips.
local function resolve_json_path()
  if io.popen then
    local p = io.popen("kpsewhich bibleref-verses.json 2>/dev/null")
    if p then
      local r = p:read("*l")
      p:close()
      if r and r ~= "" then return r end
      -- not found: kpsewhich exits non-zero and prints nothing to stdout
    end
  end
  local f = io.open("bibleref-verses.json", "r")
  if f then f:close() return "bibleref-verses.json" end
  return nil
end

-- Optional links / hidelinks parameters (defaults: on) let the .sty pass
-- the full option state in a single call; calling with four arguments
-- (spec §5.2 signature) still works.
function brx.init(provider, translation, tooltip_enabled, json_path, links, hidelinks)
  brx.provider    = provider or "logos"
  brx.translation = translation or "ESV"
  brx.tooltip     = tooltip_enabled
  brx.links       = links ~= false
  brx.hidelinks   = hidelinks ~= false
  brx.cache       = {}
  brx.curbook     = nil  -- carry-over state: reset per \bref, kept fresh on re-init
  if json_path == nil or json_path == "" then
    json_path = resolve_json_path()
  end
  if json_path then
    local f = io.open(json_path, "r")
    if f then
      local content = f:read("*a")
      f:close()
      local obj = read_json_object(content)
      for k, v in pairs(obj) do
        -- Keep only verse-reference keys: they contain a colon, or are a
        -- bare Qumran shelf mark (starts with a digit).  This also drops the
        -- _meta scalars (translation/updated/note) that the flat reader
        -- picks up from the nested object.
        if type(v) == "string" and v ~= "" and not k:match("^_")
           and (k:match(":") or k:match("^%d")) then
          brx.cache[norm_key(k)] = v
        end
      end
    end
  end
end
