-- bibleref-extra.lua
-- ---------------------------------------------------------------------------
-- Offline hyperlink / tooltip engine for bibleref-extra (v2).
--
-- Responsibilities (data only -- all *rendering* stays in TeX):
--   * parse a raw reference string (standard book or Qumran shelf mark)
--   * build a provider URL (logos | biblia | biblegateway)
--   * look up verse text in the offline cache (bible.json, one key per
--     verse, "<Book> Ch:Vs")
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

-- Non-SBL spellings that occur in real citations (Greek forms, shortened
-- US forms).  The abbreviation is kept exactly as written so provider URLs
-- are unchanged (they passed through this token before); only the full-name
-- resolution -- and therefore the verse lookup -- improves.
local ALIASES = {
  { "Exo", "Exodus" },
  { "Dtr", "Deuteronomy" },
  { "Eze", "Ezekiel" },
  { "Eccl", "Ecclesiastes" },
  { "2 Chron", "2 Chronicles" },
  { "Ob", "Obadiah" },
  { "Lk", "Luke" },
  { "Mk", "Mark" },
  { "Psa", "Psalms" },
  { "Tit", "Titus" },
  { "Sgs", "Song of Songs" },
  { "Song of Solomon", "Song of Songs" },
}

-- Alternate full names some verse sources use for a canonical book, keyed by
-- the normalised canonical full name.  The cache may key a book under a
-- different title than the engine's canonical full name (ESV titles Song of
-- Songs "Song of Solomon"), so verse lookups must try the alias too.
local FULL_ALIASES = {
  songofsongs = "Song of Solomon",
}

local abbr_of = {}      -- normalised abbr  -> SBL abbreviation (canonical case)
local full_of = {}      -- normalised abbr  -> full book name
local abbr_by_full = {} -- normalised full name -> canonical (FIRST) abbreviation
-- Built in list order, first-wins: with aliases one full name may have
-- several abbreviations; the first table entry (the SBL canonical form)
-- must win, and the result must NOT depend on pairs() order (determinism
-- contract -- pairs over abbr_of would pick a random winner).
for _, list in ipairs({ BOOKS, EXTRA, ALIASES }) do
  for _, b in ipairs(list) do
    local k = b[1]:lower():gsub("[%.%s]", "")
    abbr_of[k] = b[1]
    full_of[k] = b[2]
    local fk = b[2]:lower():gsub("[%.%s]", "")
    if abbr_by_full[fk] == nil then abbr_by_full[fk] = b[1] end
  end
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
  return (s:gsub("%s+$", ""))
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

-- Hard cap on hover text: a 40+ verse span would otherwise produce a
-- several-kilobyte tooltip; past the cap the text is cut and an ellipsis
-- appended.
local TIP_CAP = 1100
-- Safety caps for whole-chapter / chapter-span resolution (longest chapter
-- in the canon is 176 verses, Ps 119).
local MAX_VERSES_PER_CH = 300
local MAX_CHAPTER_SPAN  = 60

-- TeX ``--'' and the Unicode en / em dashes all mean "range": normalise to a
-- single hyphen so "1:10--12", "1:10–12" and "1:10—12" parse identically.
local function norm_dashes(s)
  s = s:gsub("%-%-", "-")
  s = s:gsub("\195\160", "-")      -- en dash U+2013
  s = s:gsub("\226\128\148", "-")  -- em dash U+2014
  return s
end

-- Split "<book> <refpart>" at the first space that is followed by a digit:
-- the book is the shortest leading run of tokens such that the remainder
-- starts with a digit.  Handles multi-word books ("1 Peter 2:10-3:10" ->
-- book "1 Peter", refpart "2:10-3:10") and book-only references
-- ("Jude" -> book "Jude", refpart "").
local function split_book_ref(s)
  local book, refpart = s:match("^(.-)%s+(%d.*)$")
  if book then
    return trim(book), trim(refpart)
  end
  return s, ""
end

-- Parse a refpart (dashes normalised, commas separate list items) into
-- atoms.  Each atom is a table the caller resolves against the cache:
--   { kind="v",  ch=n, v1=x, v2=y }      verses x..y of chapter n
--   { kind="cx", ch1=a, v1=x, ch2=b, v2=y }  cross-chapter span a:x .. b:y
--   { kind="ch", ch1=x, ch2=y }           whole chapters x..y
-- A bare number inherits the chapter of the previous chapter-bearing atom
-- when one exists ("1:18,21" -> v 1:18, v 1:21); otherwise it is a whole
-- chapter ("2, 3:16" -> ch 2, v 3:16; "14-17" -> chapters 14..17).
local function parse_refpart(refpart)
  local atoms = {}
  local prev_ch = nil
  for rawatom in refpart:gmatch("[^,]+") do
    local atom = trim(rawatom)
    if atom ~= "" then
      local a, b, c, d
      a, b, c, d = atom:match("^(%d+):(%d+)-(%d+):(%d+)$")
      if a then
        a, b, c, d = tonumber(a), tonumber(b), tonumber(c), tonumber(d)
        if a == c then
          table.insert(atoms, { kind = "v", ch = a, v1 = b, v2 = d })
        else
          table.insert(atoms, { kind = "cx", ch1 = a, v1 = b, ch2 = c, v2 = d })
        end
        prev_ch = c
      else
        a, b, c = atom:match("^(%d+):(%d+)-(%d+)$")
        if a then
          a, b, c = tonumber(a), tonumber(b), tonumber(c)
          table.insert(atoms, { kind = "v", ch = a, v1 = b, v2 = c })
          prev_ch = a
        else
          a, b = atom:match("^(%d+):(%d+)$")
          if a then
            a, b = tonumber(a), tonumber(b)
            table.insert(atoms, { kind = "v", ch = a, v1 = b, v2 = b })
            prev_ch = a
          else
            a, b = atom:match("^(%d+)-(%d+)$")
            if a then
              a, b = tonumber(a), tonumber(b)
              table.insert(atoms, { kind = "ch", ch1 = a, ch2 = b })
              prev_ch = nil
            else
              a = tonumber(atom:match("^(%d+)$"))
              if a then
                if prev_ch then
                  table.insert(atoms, { kind = "v", ch = prev_ch, v1 = a, v2 = a })
                else
                  table.insert(atoms, { kind = "ch", ch1 = a, ch2 = a })
                end
              end
            end
          end
        end
      end
    end
  end
  return atoms
end

-- Look up one verse ("Book Ch:V") in the cache, trying the book token as
-- written, then its SBL abbreviation, then its full name -- so a key
-- "1 Peter 1:10" is found from the input "1 Pet. 1:10" and a key "Gen 1:1"
-- from the input "Genesis 1:1".  Returns the verse text, or nil.
local function verse_text(book, ch, v)
  local seen, cands = {}, {}
  local function addc(tok)
    if not tok then return end
    local k = book_key(tok)
    if not seen[k] then
      seen[k] = true
      table.insert(cands, tok)
    end
  end
  addc(book)
  addc(book_abbr(book))
  addc(book_full(book))
  local fa = FULL_ALIASES[book_key(book_full(book))]
  if fa then addc(fa) end
  -- Explicit integer formatting: under Lua >= 5.3 a float verse number
  -- (e.g. 1.0) concatenates as "1.0", and norm_key would strip the dot,
  -- corrupting verse 1 into verse 10.
  local refkey = (" %d:%d"):format(tonumber(ch), tonumber(v))
  for _, tok in ipairs(cands) do
    local t = brx.cache[norm_key(tok .. refkey)]
    if t and t ~= "" then return t end
  end
  return nil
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

  local book, refpart = split_book_ref(norm_dashes(trim(raw)))

  if refpart ~= "" then
    local atoms = parse_refpart(refpart)
    local parts, total, truncated = {}, 0, false
    local function add(t)
      if not truncated then
        if total + #t + 1 > TIP_CAP then
          truncated = true
        else
          total = total + #t + 1
          table.insert(parts, t)
        end
      end
    end
    for _, atom in ipairs(atoms) do
      if truncated then break end
      if atom.kind == "v" then
        for v = atom.v1, atom.v2 do
          local t = verse_text(book, atom.ch, v)
          if t then add(t) end
          if truncated then break end
        end
      elseif atom.kind == "cx" then
        -- a:x runs to the end of chapter a, then b:1 runs to b:y.
        for v = atom.v1, MAX_VERSES_PER_CH do
          local t = verse_text(book, atom.ch1, v)
          if not t then break end
          add(t)
          if truncated then break end
        end
        if not truncated then
          for v = 1, atom.v2 do
            local t = verse_text(book, atom.ch2, v)
            if t then add(t) end
            if truncated then break end
          end
        end
      else -- whole-chapter span; for a single-chapter book a bare number or
        -- range is a verse (range) of chapter 1: "Jude 4" -> 1:4, "Ob 15"
        -- -> Obadiah 1:15.  Multi-chapter books keep chapter semantics, so
        -- "Esther 15" (apocryphal ch) still falls back instead of returning
        -- 1:15, and "Exo 7-12" still means chapters 7-12.  Bare "1" is
        -- chapter 1 (the whole book) everywhere: "3 John 1" -> whole book,
        -- never verse 1:1.
        if brx.single_ch[norm_key(book_full(book))]
           and not (atom.ch1 == 1 and atom.ch2 == 1) then
          local v2 = math.min(atom.ch2, MAX_VERSES_PER_CH)
          for v = atom.ch1, v2 do
            local t = verse_text(book, 1, v)
            if not t then break end
            add(t)
            if truncated then break end
          end
        else
          local span = atom.ch2 - atom.ch1
          if span < 0 then span = 0 end
          if span > MAX_CHAPTER_SPAN then span = MAX_CHAPTER_SPAN end
          for ch = atom.ch1, atom.ch1 + span do
            local v = 1
            while v <= MAX_VERSES_PER_CH do
              local t = verse_text(book, ch, v)
              if not t then break end
              add(t)
              if truncated then break end
              v = v + 1
            end
            if truncated then break end
          end
        end
      end
    end
    if #parts > 0 then
      local tip = table.concat(parts, " ")
      if truncated then tip = tip .. " \226\160\159" end
      return sanitize_tip(tip)
    end
  else
    -- Book-only reference: try a book-level cache key (older cache formats
    -- kept whole-book entries), otherwise fall through to the fallback.
    local seen, cands = {}, {}
    local function addc(tok)
      if not tok then return end
      local k = book_key(tok)
      if not seen[k] then
        seen[k] = true
        table.insert(cands, tok)
      end
    end
    addc(book)
    addc(book_abbr(book))
    addc(book_full(book))
    local fa = FULL_ALIASES[book_key(book_full(book))]
    if fa then addc(fa) end
    for _, tok in ipairs(cands) do
      local t = brx.cache[norm_key(tok)]
      if t and t ~= "" then return sanitize_tip(t) end
    end
  end

  -- Fallback navigation label (always useful, never fails).
  local label = book_full(book)
  if refpart ~= "" then label = label .. " " .. refpart end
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
-- bible.json is the primary source (one key per verse, "<Book> Ch:Vs");
-- bibleref-verses.json is kept as a compatibility fallback.
local function resolve_json_path()
  local names = { "bible.json", "bibleref-verses.json" }
  if io.popen then
    for _, name in ipairs(names) do
      local p = io.popen("kpsewhich " .. name .. " 2>/dev/null")
      if p then
        local r = p:read("*l")
        p:close()
        if r and r ~= "" then return r end
        -- not found: kpsewhich exits non-zero and prints nothing to stdout
      end
    end
  end
  for _, name in ipairs(names) do
    local f = io.open(name, "r")
    if f then f:close() return name end
  end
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
  brx.single_ch   = {}   -- normalised book -> true iff the book has 1 chapter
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
      -- Single-chapter books (max chapter number == 1 in the source), so a
      -- bare number can be read as a chapter-1 verse ("Jude 4" -> 1:4).
      -- Only books that truly have one chapter qualify; multi-chapter books
      -- keep bare numbers as chapters ("Esther 15" stays a (missing) ch 15).
      local maxch = {}
      for k in pairs(obj) do
        local book, ch = k:match("^(.+)%s+(%d+):(%d+)$")
        if book and ch then
          local bk = norm_key(book)
          local n = tonumber(ch)
          if maxch[bk] == nil or n > maxch[bk] then maxch[bk] = n end
        end
      end
      for bk, n in pairs(maxch) do
        if n == 1 then brx.single_ch[bk] = true end
      end
    end
  end
end
