# Tables and phases: how to lay out a design that stores a frame, works on it over several clock ticks, then sends the result

Use this file when the block is NOT a straight line from input to output:
it collects several inputs first, keeps numbers in a table (path metrics,
a history of decisions, a buffer, stored samples, a running sum), works on
them for some clock ticks, and only then sends its outputs. Decoders,
estimators that need a whole frame, block interleavers, sorters and frame
checkers are of this kind. The stage map of `pipeline_stage_map.md` and
`valid_pipe` do not apply here: there is no fixed number of ticks from one
input to one output.

Such a design has two parts:
- the FRAME PART: receiving the frame, counting, the work ticks and sending
  the results with s_axis_tready / m_axis_tvalid / m_axis_tlast. It is the
  same in every design, it is tested (in xsim with random input pauses and
  random m_axis_tready = '0'), and you COPY IT UNCHANGED;
- the MATHS: one process `p_math` and the line that drives `m_axis_tdata`.
  This is the only part you write.

## 1. The frame part: copy both blocks exactly

Copy the two blocks below character for character, marker lines included.
Do not rename anything, do not add a phase (no idle phase, no extra work
phase), do not change a line. The linter compares them with this file
(`frame_part_changed`, `frame_part_missing`).

Block 1 goes in the architecture's declarations. Directly ABOVE it, write
the three sizes of your design and the clock alias (these four lines are
yours to fill in):

    constant N_IN       : integer := 32;   -- inputs per frame
    constant WORK_TICKS : integer := 26;   -- clock ticks of work after the last input (at least 1)
    constant N_OUT      : integer := 1;    -- outputs per frame
    alias frame_clk : std_logic is clk;    -- the clock port of THIS entity

    -- ===== FRAME PART: declarations (copy unchanged) =====
    type phase_t is (S_RECV, S_WORK, S_SEND);
    signal phase      : phase_t;                          -- written only by p_frame
    signal in_cnt     : integer range 0 to N_IN-1;        -- number of the input taken on this tick
    signal work_cnt   : integer range 0 to WORK_TICKS-1;  -- number of the work tick
    signal out_cnt    : integer range 0 to N_OUT-1;       -- number of the output on m_axis_tdata
    signal take       : std_logic;                        -- '1': input in_cnt is taken on this tick
    signal sent       : std_logic;                        -- '1': output out_cnt is sent on this tick
    signal s_tready_i : std_logic;
    signal m_tvalid_i : std_logic;
    signal m_tlast_i  : std_logic;
    signal reset_i    : std_logic;                        -- '1' while the restart button is pressed
    signal out_ready  : std_logic;                        -- m_axis_tready, or '1' without one
    -- ===== FRAME PART END =====

Block 2 goes after `begin`. Directly ABOVE it, write the wiring to the
ports of THIS entity (yours to fill in; leave out the m_axis_tlast line only
when the entity has no m_axis_tlast port):

    reset_i       <= not rst_n;       -- active-low restart button; `rst` for an active-high one
    out_ready     <= m_axis_tready;   -- '1' when the entity has no m_axis_tready
    s_axis_tready <= s_tready_i;
    m_axis_tvalid <= m_tvalid_i;
    m_axis_tlast  <= m_tlast_i;

    -- ===== FRAME PART: control (copy unchanged) =====
    s_tready_i <= '1' when phase = S_RECV else '0';
    m_tvalid_i <= '1' when phase = S_SEND else '0';
    m_tlast_i  <= '1' when phase = S_SEND and out_cnt = N_OUT-1 else '0';
    take       <= s_axis_tvalid and s_tready_i;
    sent       <= m_tvalid_i and out_ready;

    p_frame : process (frame_clk)                         -- the only writer of phase and the counters
    begin
      if rising_edge(frame_clk) then
        if reset_i = '1' then
          phase    <= S_RECV;
          in_cnt   <= 0;
          work_cnt <= 0;
          out_cnt  <= 0;
        else
          case phase is
            when S_RECV =>
              if take = '1' then
                if in_cnt = N_IN-1 then
                  in_cnt <= 0;
                  phase  <= S_WORK;
                else
                  in_cnt <= in_cnt + 1;
                end if;
              end if;
            when S_WORK =>
              if work_cnt = WORK_TICKS-1 then
                work_cnt <= 0;
                phase    <= S_SEND;
              else
                work_cnt <= work_cnt + 1;
              end if;
            when S_SEND =>
              if sent = '1' then
                if out_cnt = N_OUT-1 then
                  out_cnt <= 0;
                  phase   <= S_RECV;
                else
                  out_cnt <= out_cnt + 1;
                end if;
              end if;
          end case;
        end if;
      end if;
    end process p_frame;
    -- ===== FRAME PART END =====

What the frame part does, tick by tick:
- `S_RECV`: s_axis_tready = '1'. On a tick with `take = '1'`, input number
  `in_cnt` (0 to N_IN-1) is on s_axis_tdata. After input N_IN-1 it goes to
  `S_WORK`. s_axis_tlast is not needed: the count ends the frame.
- `S_WORK`: exactly WORK_TICKS ticks, numbered `work_cnt` = 0 to
  WORK_TICKS-1, then `S_SEND`. No input is taken and nothing is sent.
- `S_SEND`: m_axis_tvalid = '1' and output number `out_cnt` must be on
  m_axis_tdata. It moves to the next output only on a tick with
  `sent = '1'`, so the output stays the same while m_axis_tready = '0'.
  m_axis_tlast = '1' with output N_OUT-1. Then back to `S_RECV`.
- Reset (reset_i = '1') goes straight to `S_RECV` with every counter at 0:
  the design takes inputs right after reset.

## 2. The maths: the only part you write

ONE clocked process `p_math` is the only writer of every maths signal
(tables, sums, stored samples, results), reset included. Its shape:

    p_math : process (frame_clk)
    begin
      if rising_edge(frame_clk) then
        if reset_i = '1' then
          -- every maths signal to its reset value
        elsif phase = S_RECV and take = '1' then
          -- input number in_cnt is s_axis_tdata NOW; this is the only tick it is there
          -- in_cnt = 0 is the first input of a new frame: set the frame's start values here
        elsif phase = S_WORK then
          -- work tick number work_cnt
        end if;
      end if;
    end process p_math;

    m_axis_tdata <= ...;   -- output number out_cnt (one concurrent line)

- Use every input on the tick it is taken (`phase = S_RECV and take = '1'`).
  There is no tick on which an input is taken and thrown away.
- The start values of a frame (sums cleared, a table's first values) are set
  together with input 0 (`in_cnt = 0`), not on a separate tick.
- A step that needs the result of the step before it goes in the next work
  tick: step k on `work_cnt = k`. Choose WORK_TICKS = the number of such
  steps (plus a tick to load and a tick to finish, if you need them). When
  all the work is done while receiving, WORK_TICKS = 1.
- Every result is final at the end of the last work tick
  (`work_cnt = WORK_TICKS-1`). In `S_SEND`, p_math changes nothing that
  m_axis_tdata reads.
- `m_axis_tdata` is ONE concurrent line: a result register when N_OUT = 1,
  a table indexed by `out_cnt` when N_OUT > 1.
- Never write phase, in_cnt, work_cnt, out_cnt, take, sent, s_tready_i,
  m_tvalid_i, m_tlast_i, reset_i or out_ready anywhere else (linter:
  `multiple_drivers`). Read them as often as you like.
- An ANGLE (atan2, arctan, the phase of a complex number or of a sum) is
  never written by hand: copy the tested ANGLE PART of `angle_part.md`
  (its own process p_angle writes the ang_ signals; p_math sets its inputs
  and reads ang_out).

## 3. The tables

- A table of N numbers of W bits is an ARRAY TYPE, never one long vector:
      type table_t is array (0 to N-1) of unsigned(W-1 downto 0);
      signal table : table_t;                       -- table(k) is one W-bit number
  With `signal table : unsigned(N-1 downto 0)` the name `table(k)` is ONE
  bit, and `table(k) <= to_unsigned(...)` does not compile.
- When every entry of the new table is worked out from the OLD table,
  read the signal and assign the signal: all reads in one clock tick see the
  old values. Work the candidates out in variables, then assign each entry
  once.
- N entries that are treated alike are written as a loop over `k`, in full:
      for k in 0 to N-1 loop
        table(k) <= table(k) + step;
      end loop;
- A comparison gives true/false, a std_logic takes '1' or '0':
  `flag <= '1' when a = b else '0';`, never `flag <= (a = b);`.

## 4. Finish every step

- Every step of the spec is written as code. A comment such as "simplified
  for now", "placeholder" or "would be computed here" is an unfinished design
  (linter: `placeholder`) and is rejected. When a step is long, write it
  as a loop or as a function declared in the architecture, not as a note.

## Complete small example (VHDL-93 and VHDL-2008, passes xsim)

Takes 4 numbers (unsigned, s_axis_tdata(7 downto 0)), adds them up while
receiving, works 1 tick (doubles the sum), then sends 4 outputs: the inputs
in reverse order, each plus the doubled sum. It is here for its LAYOUT: the
frame part copied unchanged, the four lines above each block, and the maths
in `p_math`.

    library ieee;
    use ieee.std_logic_1164.all;
    use ieee.numeric_std.all;

    entity frame_block is
      port (
        clk           : in  std_logic;
        rst_n         : in  std_logic;
        s_axis_tvalid : in  std_logic;
        s_axis_tready : out std_logic;
        s_axis_tdata  : in  std_logic_vector(31 downto 0);
        s_axis_tlast  : in  std_logic;
        m_axis_tvalid : out std_logic;
        m_axis_tready : in  std_logic;
        m_axis_tdata  : out std_logic_vector(15 downto 0);
        m_axis_tlast  : out std_logic
      );
    end entity frame_block;

    architecture rtl of frame_block is
      constant N_IN       : integer := 4;    -- inputs per frame
      constant WORK_TICKS : integer := 1;    -- clock ticks of work after the last input (at least 1)
      constant N_OUT      : integer := 4;    -- outputs per frame
      alias frame_clk : std_logic is clk;    -- the clock port of THIS entity

      -- ===== FRAME PART: declarations (copy unchanged) =====
      type phase_t is (S_RECV, S_WORK, S_SEND);
      signal phase      : phase_t;                          -- written only by p_frame
      signal in_cnt     : integer range 0 to N_IN-1;        -- number of the input taken on this tick
      signal work_cnt   : integer range 0 to WORK_TICKS-1;  -- number of the work tick
      signal out_cnt    : integer range 0 to N_OUT-1;       -- number of the output on m_axis_tdata
      signal take       : std_logic;                        -- '1': input in_cnt is taken on this tick
      signal sent       : std_logic;                        -- '1': output out_cnt is sent on this tick
      signal s_tready_i : std_logic;
      signal m_tvalid_i : std_logic;
      signal m_tlast_i  : std_logic;
      signal reset_i    : std_logic;                        -- '1' while the restart button is pressed
      signal out_ready  : std_logic;                        -- m_axis_tready, or '1' without one
      -- ===== FRAME PART END =====

      type table_t is array (0 to N_IN-1) of unsigned(7 downto 0);
      signal table : table_t;                   -- the inputs of the frame
      signal sum   : unsigned(15 downto 0);     -- written only by p_math
    begin
      reset_i       <= not rst_n;       -- active-low restart button; `rst` for an active-high one
      out_ready     <= m_axis_tready;   -- '1' when the entity has no m_axis_tready
      s_axis_tready <= s_tready_i;
      m_axis_tvalid <= m_tvalid_i;
      m_axis_tlast  <= m_tlast_i;

      -- ===== FRAME PART: control (copy unchanged) =====
      s_tready_i <= '1' when phase = S_RECV else '0';
      m_tvalid_i <= '1' when phase = S_SEND else '0';
      m_tlast_i  <= '1' when phase = S_SEND and out_cnt = N_OUT-1 else '0';
      take       <= s_axis_tvalid and s_tready_i;
      sent       <= m_tvalid_i and out_ready;

      p_frame : process (frame_clk)                         -- the only writer of phase and the counters
      begin
        if rising_edge(frame_clk) then
          if reset_i = '1' then
            phase    <= S_RECV;
            in_cnt   <= 0;
            work_cnt <= 0;
            out_cnt  <= 0;
          else
            case phase is
              when S_RECV =>
                if take = '1' then
                  if in_cnt = N_IN-1 then
                    in_cnt <= 0;
                    phase  <= S_WORK;
                  else
                    in_cnt <= in_cnt + 1;
                  end if;
                end if;
              when S_WORK =>
                if work_cnt = WORK_TICKS-1 then
                  work_cnt <= 0;
                  phase    <= S_SEND;
                else
                  work_cnt <= work_cnt + 1;
                end if;
              when S_SEND =>
                if sent = '1' then
                  if out_cnt = N_OUT-1 then
                    out_cnt <= 0;
                    phase   <= S_RECV;
                  else
                    out_cnt <= out_cnt + 1;
                  end if;
                end if;
            end case;
          end if;
        end if;
      end process p_frame;
      -- ===== FRAME PART END =====

      p_math : process (frame_clk)              -- the only writer of table and sum
        variable x : unsigned(7 downto 0);
      begin
        if rising_edge(frame_clk) then
          if reset_i = '1' then
            table <= (others => (others => '0'));
            sum   <= (others => '0');
          elsif phase = S_RECV and take = '1' then
            x := unsigned(s_axis_tdata(7 downto 0));
            table(in_cnt) <= x;
            if in_cnt = 0 then                  -- first input of a new frame: start value of the sum
              sum <= resize(x, 16);
            else
              sum <= sum + resize(x, 16);
            end if;
          elsif phase = S_WORK then             -- work tick 0: double the sum
            sum <= shift_left(sum, 1);
          end if;
        end if;
      end process p_math;

      m_axis_tdata <= std_logic_vector(resize(table(N_OUT-1 - out_cnt), 16) + sum);   -- output out_cnt
    end architecture rtl;
