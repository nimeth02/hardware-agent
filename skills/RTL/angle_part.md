# Angle part: atan2(y, x) in a design that works in phases (tested, copy it unchanged)

Use this file when the spec asks for the angle of two numbers: `atan2`,
`arctan`, `atan(y/x)`, the phase of a complex number or of a correlation sum,
and the design works in phases (receive a frame, work, send) with the FRAME
PART of `tables_and_phases.md`.

NEVER write your own angle steps (CORDIC), angle table or quadrant fix.
Copy the two blocks below unchanged. On 2026-12-02 every CFO estimator run
wrote its own angle steps: a table entry was wrong, the steps turned the
wrong way, and when the sums were small (15 to 28) the steps had no digits
left to work with, so every answer was wrong. This part
first scales both numbers up by the same amount (the angle stays the same) and
then takes 30 angle steps.

What it gives: `ang_out` = atan2(ang_in_y, ang_in_x) in radians times 2**30
(`ANG_F` = 30), from -pi to pi, the same as MATLAB's atan2: atan2(0, 0) = 0,
atan2(0, negative) = +pi. Error at most 6 units of 2**-30 (5e-9 rad) for every
input size (checked on 200,000 random pairs, from +-1 to the largest numbers).

How long it takes: ANG_TICKS = 39 clock ticks (1 to take the two numbers, 1 to
turn them into the right half, 6 to scale them up, 1 to hand over, 30 angle
steps). Every tick does one small job, so every tick fits a 100 MHz clock
(10 ns): measured after place and route on the xc7z020clg400-1, the slowest
tick has 1.6 ns to spare in the example below and 1.3 ns in the CFO
estimator. The first version of this part (2026-12-02) took the numbers,
turned them and scaled them up in ONE tick; that tick needed 19 ns and run
7f20d7b7 (2026-12-03) failed timing with WNS -9.118 ns although its
simulation had passed.

## 1. Where each piece goes

1. The width of your two numbers, one line you fill in, directly ABOVE block 1:

       constant ANG_IN_W : integer := 40;     -- width of the two numbers whose angle is wanted (at most 60)

2. Block 1 (declarations, copy unchanged). Put it BEFORE the frame sizes of
   `tables_and_phases.md`, because WORK_TICKS uses ANG_TICKS:

       constant WORK_TICKS : integer := ANG_TICKS + 4;  -- the angle, then four ticks to scale it

3. After `begin`: three wiring lines you fill in, then block 2 (process,
   copy unchanged):

       ang_in_x  <= acc_r;                                              -- x of atan2(y, x), a signed(ANG_IN_W-1 downto 0) of yours
       ang_in_y  <= acc_i;                                              -- y of atan2(y, x)
       ang_start <= '1' when phase = S_WORK and work_cnt = 0 else '0';  -- the tick both numbers are final

4. In `p_math`, read `ang_out` on work tick `work_cnt = ANG_TICKS` (ANG_TICKS
   ticks after the tick with ang_start = '1'). Before that tick it is not final.

## 2. The two blocks

Block 1, in the architecture's declarations:

    -- ===== ANGLE PART: declarations (copy unchanged) =====
    constant ANG_STEPS   : integer := 30;                 -- angle steps, one per clock tick
    constant ANG_PREP_N  : integer := 9;                  -- ticks before the first step: take, turn, 6 x scale up, hand over
    constant ANG_TICKS   : integer := ANG_PREP_N + ANG_STEPS;  -- ticks from ang_start until ang_out is final (39)
    constant ANG_F       : integer := 30;                 -- ang_out = angle in radians * 2**ANG_F
    constant ANG_ZW      : integer := 34;                 -- width of ang_out (-pi .. pi needs 33 bits)
    constant ANG_W       : integer := ((ANG_IN_W + 3) + 44 + abs((ANG_IN_W + 3) - 44)) / 2;  -- larger of ANG_IN_W + 3 and 44
    constant ANG_HALF_PI : integer := 1686629713;         -- pi/2 * 2**30
    type ang_table_t is array (0 to ANG_STEPS-1) of integer;
    constant ANG_ATAN    : ang_table_t := (843314857, 497837829, 263043837, 133525159, 67021687, 33543516,
                                           16775851, 8388437, 4194283, 2097149, 1048576, 524288,
                                           262144, 131072, 65536, 32768, 16384, 8192,
                                           4096, 2048, 1024, 512, 256, 128,
                                           64, 32, 16, 8, 4, 2);   -- atan(2**-k) * 2**30
    signal ang_in_x  : signed(ANG_IN_W-1 downto 0);       -- x of atan2(y, x), driven by the design
    signal ang_in_y  : signed(ANG_IN_W-1 downto 0);       -- y of atan2(y, x), driven by the design
    signal ang_start : std_logic;                         -- '1' for one tick: take ang_in_x and ang_in_y
    signal ang_out   : signed(ANG_ZW-1 downto 0);         -- atan2(y, x) * 2**ANG_F, final ANG_TICKS ticks after ang_start
    signal ang_px    : signed(ANG_W-1 downto 0);          -- x and y while they are turned and scaled up (prep ticks)
    signal ang_py    : signed(ANG_W-1 downto 0);
    signal ang_pz    : signed(ANG_ZW-1 downto 0);         -- 0, +pi or -pi from the turn
    signal ang_prep  : integer range 0 to ANG_PREP_N-1;   -- 0: no prep tick; 1: turn; 2 to 7: scale up; 8: hand over
    signal ang_x     : signed(ANG_W-1 downto 0);          -- x, y and the angle so far during the angle steps
    signal ang_y     : signed(ANG_W-1 downto 0);
    signal ang_z     : signed(ANG_ZW-1 downto 0);
    signal ang_step  : integer range 0 to ANG_STEPS;      -- number of the angle step; ANG_STEPS: finished
    -- ===== ANGLE PART END =====

Block 2, after `begin` (under the three wiring lines):

    -- ===== ANGLE PART: process (copy unchanged) =====
    p_angle : process (frame_clk)                         -- the only writer of ang_px, ang_py, ang_pz, ang_prep, ang_x, ang_y, ang_z, ang_step
      variable s : integer range 1 to 32;
    begin
      if rising_edge(frame_clk) then
        if reset_i = '1' then
          ang_px   <= (others => '0');
          ang_py   <= (others => '0');
          ang_pz   <= (others => '0');
          ang_prep <= 0;
          ang_x    <= (others => '0');
          ang_y    <= (others => '0');
          ang_z    <= (others => '0');
          ang_step <= ANG_STEPS;
        elsif ang_start = '1' then                        -- tick 0: take the two numbers
          ang_px   <= resize(ang_in_x, ANG_W);
          ang_py   <= resize(ang_in_y, ANG_W);
          ang_pz   <= (others => '0');
          ang_prep <= 1;
          ang_step <= ANG_STEPS;
        elsif ang_prep = 1 then                           -- tick 1: turn into the right half (x >= 0)
          if ang_px = 0 and ang_py = 0 then               -- atan2(0, 0) = 0
            ang_px <= to_signed(1, ANG_W);
          elsif ang_px(ANG_W-1) = '1' then                -- x < 0 (the sign bit)
            ang_px <= -ang_px;
            ang_py <= -ang_py;
            if ang_py(ANG_W-1) = '1' then                 -- y < 0
              ang_pz <= -shift_left(to_signed(ANG_HALF_PI, ANG_ZW), 1);   -- -pi
            else
              ang_pz <= shift_left(to_signed(ANG_HALF_PI, ANG_ZW), 1);    -- +pi
            end if;
          end if;
          ang_prep <= 2;
        elsif ang_prep > 1 and ang_prep < ANG_PREP_N-1 then   -- ticks 2 to 7: scale x and y up together (same angle, more digits)
          for j in 5 downto 0 loop                        -- by 32, 16, 8, 4, 2, 1 places, one size per tick
            s := 2**j;
            if ang_prep = 7 - j and
               (shift_right(ang_px, ANG_W-3-s) = 0 or shift_right(ang_px, ANG_W-3-s) = -1) and
               (shift_right(ang_py, ANG_W-3-s) = 0 or shift_right(ang_py, ANG_W-3-s) = -1) then
              ang_px <= shift_left(ang_px, s);
              ang_py <= shift_left(ang_py, s);
            end if;
          end loop;
          ang_prep <= ang_prep + 1;
        elsif ang_prep = ANG_PREP_N-1 then                -- tick 8: hand over to the angle steps
          ang_x    <= ang_px;
          ang_y    <= ang_py;
          ang_z    <= ang_pz;
          ang_step <= 0;
          ang_prep <= 0;
        elsif ang_step < ANG_STEPS then                   -- angle step ang_step: turn (x, y) until y = 0
          if ang_y(ANG_W-1) = '0' then                    -- y >= 0 (the sign bit)
            ang_x <= ang_x + shift_right(ang_y, ang_step);
            ang_y <= ang_y - shift_right(ang_x, ang_step);
            ang_z <= ang_z + to_signed(ANG_ATAN(ang_step), ANG_ZW);
          else
            ang_x <= ang_x - shift_right(ang_y, ang_step);
            ang_y <= ang_y + shift_right(ang_x, ang_step);
            ang_z <= ang_z - to_signed(ANG_ATAN(ang_step), ANG_ZW);
          end if;
          ang_step <= ang_step + 1;
        end if;
      end if;
    end process p_angle;
    ang_out <= ang_z;
    -- ===== ANGLE PART END =====

## 3. Rules

- Copy both blocks character for character, marker lines included. The linter
  compares them with this file (`angle_part_changed`, `angle_part_missing`,
  `angle_part_wiring`). Change your own lines, never the part. A file with
  the older block (`ANG_TICKS := ANG_STEPS + 1`, variables `vx, vy`) fails
  timing: replace both blocks with the ones above.
- ang_in_x and ang_in_y must hold their final values on the tick with
  ang_start = '1': drive them from registers p_math finished earlier (sums that
  ended with the last input are final on work tick 0).
- p_angle is the only writer of ang_px, ang_py, ang_pz, ang_prep, ang_x,
  ang_y, ang_z and ang_step; p_math is the only writer of your own maths
  signals. Read ang_out as often as you like.
- ONE JOB PER CLOCK TICK in your own maths too. At 100 MHz a tick is 10 ns:
  room for ONE multiply, or ONE add / subtract / sign change of wide numbers,
  or one read of a stored value, never two of them one after the other. Give
  each job its own tick and its own register. Measured on the xc7z020 in run
  7f20d7b7: read a stored sample + multiply + add + add to the running sum in
  one tick = 11.8 ns; multiply + size + rounding + saturation in one tick =
  16.7 ns. Both are over the 10 ns limit, and no checker sees it before the
  layout step.
- Turning the angle into the output number takes FOUR ticks, as in the example
  below: (1) multiply ang_out by ONE integer constant K = scale * 2**KF,
  nothing else; (2) size and sign apart, the sign read from the top bit;
  (3) add half and shift right by ANG_F + KF (ties away from zero);
  (4) saturate and put the sign back. Never fold these into one tick.
  For a CFO estimate theta / (2*pi*L) in Q1.15 with L = 16:
  K = 2**15 / (32*pi) * 2**20 = 341782638, KF = 20, shift by ANG_F + KF = 50.
  Work K out in Python or MATLAB, never by hand.
- The product of ang_out (ANG_ZW bits) and K (32 bits) is ANG_ZW + 32 bits
  wide; declare it with those names.
- Sums of products before the angle (a correlation) take four ticks per pair:
  the pair, its products, the pair's sum, the running sum. A '1' flag travels
  with the pair so only real pairs are added. These lines are from the tested
  CFO estimator (its p_math, after the reset branch):

      -- correlation tick 1 (while receiving): keep the first half; pair every later sample with its stored one
      c_v1 <= '0';
      if phase = S_RECV and take = '1' then
        i2 := signed(s_axis_tdata(31 downto 16));
        q2 := signed(s_axis_tdata(15 downto 0));
        if in_cnt < H then
          mem_i(in_cnt) <= i2;
          mem_q(in_cnt) <= q2;
        else
          c_i1 <= mem_i(in_cnt - H);
          c_q1 <= mem_q(in_cnt - H);
          c_i2 <= i2;
          c_q2 <= q2;
          c_v1 <= '1';
        end if;
      end if;

      -- correlation tick 2: the four products of the pair, nothing else
      p_ii <= c_i1 * c_i2;
      p_qq <= c_q1 * c_q2;
      p_iq <= c_i1 * c_q2;
      p_qi <= c_q1 * c_i2;
      c_v2 <= c_v1;

      -- correlation tick 3: conj(r[n]) * r[n+16] = (I1*I2 + Q1*Q2) + j (I1*Q2 - Q1*I2)
      s_r  <= resize(p_ii, S_W+S_W+1) + resize(p_qq, S_W+S_W+1);
      s_i  <= resize(p_iq, S_W+S_W+1) - resize(p_qi, S_W+S_W+1);
      c_v3 <= c_v2;

      -- correlation tick 4: add the pair to the sums; the first input of a frame clears them
      if phase = S_RECV and take = '1' and in_cnt = 0 then
        acc_r <= (others => '0');
        acc_i <= (others => '0');
      elsif c_v3 = '1' then
        acc_r <= acc_r + resize(s_r, ANG_IN_W);
        acc_i <= acc_i + resize(s_i, ANG_IN_W);
      end if;

  There the sums are final 3 work ticks after the last input:
  `constant CORR_TICKS : integer := 3;`,
  `ang_start <= '1' when phase = S_WORK and work_cnt = CORR_TICKS else '0';`,
  `WORK_TICKS = CORR_TICKS + ANG_TICKS + 4`, and the scaling ticks are
  `work_cnt = CORR_TICKS + ANG_TICKS` to `CORR_TICKS + ANG_TICKS + 3`.
- Keep WORK_TICKS + N_OUT below 64. The testbench holds one input for at most
  64 clock ticks while the design is busy and then reports "s_axis_tready
  never rose (deadlock)". One angle with its scaling uses 43 ticks, so a
  second angle in the same frame does not fit.

## Complete small example (VHDL-93 and VHDL-2008, passes xsim and the 10 ns layout check)

Takes 8 complex samples (I = s_axis_tdata(31 downto 16), Q = s_axis_tdata(15
downto 0)), adds them up while receiving, and sends one answer per frame:
round(atan2(sum Q, sum I) / pi * 2**15), saturated to 32767 (+pi). It passed
xsim in VHDL-93 and VHDL-2008 on 4 random sets of 73 frames (all-zero frames,
exactly +pi and +-pi/2, inputs of only +-1 and +-2, the largest inputs), also
with random input pauses and m_axis_tready = '0', and Vivado place and route
at 10 ns on the xc7z020clg400-1 with no failing path. It is here for its
LAYOUT: the angle part and the frame part copied unchanged, your lines above
each block, the maths in p_math with one job per tick.

    library ieee;
    use ieee.std_logic_1164.all;
    use ieee.numeric_std.all;

    entity frame_phase is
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
    end entity frame_phase;

    architecture rtl of frame_phase is
      constant ANG_IN_W : integer := 20;     -- width of the two numbers whose angle is wanted

      -- ===== ANGLE PART: declarations (copy unchanged) =====
      constant ANG_STEPS   : integer := 30;                 -- angle steps, one per clock tick
      constant ANG_PREP_N  : integer := 9;                  -- ticks before the first step: take, turn, 6 x scale up, hand over
      constant ANG_TICKS   : integer := ANG_PREP_N + ANG_STEPS;  -- ticks from ang_start until ang_out is final (39)
      constant ANG_F       : integer := 30;                 -- ang_out = angle in radians * 2**ANG_F
      constant ANG_ZW      : integer := 34;                 -- width of ang_out (-pi .. pi needs 33 bits)
      constant ANG_W       : integer := ((ANG_IN_W + 3) + 44 + abs((ANG_IN_W + 3) - 44)) / 2;  -- larger of ANG_IN_W + 3 and 44
      constant ANG_HALF_PI : integer := 1686629713;         -- pi/2 * 2**30
      type ang_table_t is array (0 to ANG_STEPS-1) of integer;
      constant ANG_ATAN    : ang_table_t := (843314857, 497837829, 263043837, 133525159, 67021687, 33543516,
                                             16775851, 8388437, 4194283, 2097149, 1048576, 524288,
                                             262144, 131072, 65536, 32768, 16384, 8192,
                                             4096, 2048, 1024, 512, 256, 128,
                                             64, 32, 16, 8, 4, 2);   -- atan(2**-k) * 2**30
      signal ang_in_x  : signed(ANG_IN_W-1 downto 0);       -- x of atan2(y, x), driven by the design
      signal ang_in_y  : signed(ANG_IN_W-1 downto 0);       -- y of atan2(y, x), driven by the design
      signal ang_start : std_logic;                         -- '1' for one tick: take ang_in_x and ang_in_y
      signal ang_out   : signed(ANG_ZW-1 downto 0);         -- atan2(y, x) * 2**ANG_F, final ANG_TICKS ticks after ang_start
      signal ang_px    : signed(ANG_W-1 downto 0);          -- x and y while they are turned and scaled up (prep ticks)
      signal ang_py    : signed(ANG_W-1 downto 0);
      signal ang_pz    : signed(ANG_ZW-1 downto 0);         -- 0, +pi or -pi from the turn
      signal ang_prep  : integer range 0 to ANG_PREP_N-1;   -- 0: no prep tick; 1: turn; 2 to 7: scale up; 8: hand over
      signal ang_x     : signed(ANG_W-1 downto 0);          -- x, y and the angle so far during the angle steps
      signal ang_y     : signed(ANG_W-1 downto 0);
      signal ang_z     : signed(ANG_ZW-1 downto 0);
      signal ang_step  : integer range 0 to ANG_STEPS;      -- number of the angle step; ANG_STEPS: finished
      -- ===== ANGLE PART END =====

      constant N_IN       : integer := 8;              -- inputs per frame
      constant WORK_TICKS : integer := ANG_TICKS + 4;  -- the angle, then four ticks to scale it
      constant N_OUT      : integer := 1;              -- outputs per frame
      alias frame_clk : std_logic is clk;              -- the clock port of THIS entity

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

      -- maths: phase of the frame's sum as a fraction of pi, Q1.15
      constant PHASE_K    : integer := 683565276;      -- 2**15 / pi * 2**PHASE_KF
      constant PHASE_KF   : integer := 16;
      constant PHASE_K_W  : integer := 32;             -- width of PHASE_K
      constant ANG_OUT_W  : integer := ANG_ZW;         -- width of ang_out
      signal sum_i, sum_q : signed(ANG_IN_W-1 downto 0);            -- written only by p_math
      signal sc_prod      : signed(ANG_OUT_W+PHASE_K_W-1 downto 0); -- scaling tick 1: ang_out * PHASE_K
      signal sc_mag       : signed(ANG_OUT_W+PHASE_K_W-1 downto 0); -- scaling tick 2: its size without the sign
      signal sc_neg       : std_logic;                              --                 '1': the product was negative
      signal sc_q         : signed(ANG_OUT_W+PHASE_K_W-1 downto 0); -- scaling tick 3: rounded, fraction bits dropped
      signal phase_q15    : signed(15 downto 0);                    -- scaling tick 4: the answer of the frame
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

      ang_in_x  <= sum_i;                                              -- x of atan2(y, x)
      ang_in_y  <= sum_q;                                              -- y of atan2(y, x)
      ang_start <= '1' when phase = S_WORK and work_cnt = 0 else '0';  -- the sums are final on work tick 0

      -- ===== ANGLE PART: process (copy unchanged) =====
      p_angle : process (frame_clk)                         -- the only writer of ang_px, ang_py, ang_pz, ang_prep, ang_x, ang_y, ang_z, ang_step
        variable s : integer range 1 to 32;
      begin
        if rising_edge(frame_clk) then
          if reset_i = '1' then
            ang_px   <= (others => '0');
            ang_py   <= (others => '0');
            ang_pz   <= (others => '0');
            ang_prep <= 0;
            ang_x    <= (others => '0');
            ang_y    <= (others => '0');
            ang_z    <= (others => '0');
            ang_step <= ANG_STEPS;
          elsif ang_start = '1' then                        -- tick 0: take the two numbers
            ang_px   <= resize(ang_in_x, ANG_W);
            ang_py   <= resize(ang_in_y, ANG_W);
            ang_pz   <= (others => '0');
            ang_prep <= 1;
            ang_step <= ANG_STEPS;
          elsif ang_prep = 1 then                           -- tick 1: turn into the right half (x >= 0)
            if ang_px = 0 and ang_py = 0 then               -- atan2(0, 0) = 0
              ang_px <= to_signed(1, ANG_W);
            elsif ang_px(ANG_W-1) = '1' then                -- x < 0 (the sign bit)
              ang_px <= -ang_px;
              ang_py <= -ang_py;
              if ang_py(ANG_W-1) = '1' then                 -- y < 0
                ang_pz <= -shift_left(to_signed(ANG_HALF_PI, ANG_ZW), 1);   -- -pi
              else
                ang_pz <= shift_left(to_signed(ANG_HALF_PI, ANG_ZW), 1);    -- +pi
              end if;
            end if;
            ang_prep <= 2;
          elsif ang_prep > 1 and ang_prep < ANG_PREP_N-1 then   -- ticks 2 to 7: scale x and y up together (same angle, more digits)
            for j in 5 downto 0 loop                        -- by 32, 16, 8, 4, 2, 1 places, one size per tick
              s := 2**j;
              if ang_prep = 7 - j and
                 (shift_right(ang_px, ANG_W-3-s) = 0 or shift_right(ang_px, ANG_W-3-s) = -1) and
                 (shift_right(ang_py, ANG_W-3-s) = 0 or shift_right(ang_py, ANG_W-3-s) = -1) then
                ang_px <= shift_left(ang_px, s);
                ang_py <= shift_left(ang_py, s);
              end if;
            end loop;
            ang_prep <= ang_prep + 1;
          elsif ang_prep = ANG_PREP_N-1 then                -- tick 8: hand over to the angle steps
            ang_x    <= ang_px;
            ang_y    <= ang_py;
            ang_z    <= ang_pz;
            ang_step <= 0;
            ang_prep <= 0;
          elsif ang_step < ANG_STEPS then                   -- angle step ang_step: turn (x, y) until y = 0
            if ang_y(ANG_W-1) = '0' then                    -- y >= 0 (the sign bit)
              ang_x <= ang_x + shift_right(ang_y, ang_step);
              ang_y <= ang_y - shift_right(ang_x, ang_step);
              ang_z <= ang_z + to_signed(ANG_ATAN(ang_step), ANG_ZW);
            else
              ang_x <= ang_x - shift_right(ang_y, ang_step);
              ang_y <= ang_y + shift_right(ang_x, ang_step);
              ang_z <= ang_z - to_signed(ANG_ATAN(ang_step), ANG_ZW);
            end if;
            ang_step <= ang_step + 1;
          end if;
        end if;
      end process p_angle;
      ang_out <= ang_z;
      -- ===== ANGLE PART END =====

      p_math : process (frame_clk)                          -- the only writer of sum_i, sum_q, sc_prod, sc_mag, sc_neg, sc_q, phase_q15
        variable xi, xq : signed(15 downto 0);
      begin
        if rising_edge(frame_clk) then
          if reset_i = '1' then
            sum_i     <= (others => '0');
            sum_q     <= (others => '0');
            sc_prod   <= (others => '0');
            sc_mag    <= (others => '0');
            sc_neg    <= '0';
            sc_q      <= (others => '0');
            phase_q15 <= (others => '0');
          elsif phase = S_RECV and take = '1' then
            xi := signed(s_axis_tdata(31 downto 16));
            xq := signed(s_axis_tdata(15 downto 0));
            if in_cnt = 0 then                              -- first input of a new frame: start value of the sums
              sum_i <= resize(xi, ANG_IN_W);
              sum_q <= resize(xq, ANG_IN_W);
            else
              sum_i <= sum_i + resize(xi, ANG_IN_W);
              sum_q <= sum_q + resize(xq, ANG_IN_W);
            end if;
          elsif phase = S_WORK and work_cnt = ANG_TICKS then       -- ang_out is final. Scaling tick 1: the multiply, nothing else
            sc_prod <= ang_out * to_signed(PHASE_K, PHASE_K_W);
          elsif phase = S_WORK and work_cnt = ANG_TICKS + 1 then   -- scaling tick 2: size and sign apart
            if sc_prod(ANG_OUT_W+PHASE_K_W-1) = '1' then           -- negative (the sign bit)
              sc_mag <= -sc_prod;
              sc_neg <= '1';
            else
              sc_mag <= sc_prod;
              sc_neg <= '0';
            end if;
          elsif phase = S_WORK and work_cnt = ANG_TICKS + 2 then   -- scaling tick 3: round (ties away from zero), drop the fraction bits
            sc_q <= shift_right(sc_mag + shift_left(to_signed(1, ANG_OUT_W+PHASE_K_W), ANG_F+PHASE_KF-1), ANG_F+PHASE_KF);
          elsif phase = S_WORK and work_cnt = ANG_TICKS + 3 then   -- scaling tick 4: saturate, put the sign back: round(angle / pi * 2**15)
            if sc_neg = '1' then
              phase_q15 <= resize(-sc_q, 16);
            elsif sc_q > 32767 then                         -- +pi gives 32768: saturate
              phase_q15 <= to_signed(32767, 16);
            else
              phase_q15 <= resize(sc_q, 16);
            end if;
          end if;
        end if;
      end process p_math;

      m_axis_tdata <= std_logic_vector(phase_q15);          -- output out_cnt (only one per frame)
    end architecture rtl;
