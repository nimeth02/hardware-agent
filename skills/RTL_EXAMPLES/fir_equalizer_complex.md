applies_when: equalizer, fir filter, fir equalizer, complex fir

# WORKED EXAMPLE: complex FIR equalizer (9 taps, fixed coefficients, one sample per clock)

This is a COMPLETE design that passed the real simulation (2026-11-13: 300
input samples, 300 output beats, 0 mismatches against a bit-exact model, with
the spec's coefficient table AND with an arbitrary 9-tap complex filter, with
and without clocks that carry no input) and every lint check. It is given to
you because the spec you were handed is this kind of design. The rule files
above say HOW to write RTL; this file shows one finished answer that follows
them.

How to use it:
- If your spec has the same formula, `y[n] = sum over k of h[k] * x[n-k]`
  with complex h and x, keep rows s2..s7 exactly as they are.
- Take the entity name (same letters, same upper/lower case), the port names,
  the port widths, the bit position of I and Q, the number of taps and EVERY
  coefficient value from YOUR spec, never from this file. A coefficient is
  written as its value times 2**C_F: 1.0 in Q2.14 is 16384, 0.5 is 8192,
  -0.25 is -4096.
- A different number of taps: add or remove the `xK`, `HK_RE`, `HK_IM`,
  `prrK`, `pqiK`, `priK`, `pqrK`, `tiK`, `tqK` names and regroup the sums of
  row s5. Do not add rows, do not remove rows, do not merge rows.

The five mistakes this example exists to prevent:
1. `advance <= '1';`. The spec has no m_axis_tready port, so the rows move on
   EVERY clock. `advance <= s_axis_tvalid;` freezes the rows when the input
   stops: the last results never come out and m_axis_tvalid stays '1' with
   the same data on every clock (equalizer 2026-11-12: 20 inputs, 108 output
   beats).
2. A FIR is not a delay line. EVERY tap is multiplied by its coefficient and
   added, also the taps whose coefficient is 0 in today's table (the build
   removes a multiply by 0 by itself). A design that only passes the input
   through nine registers gives the right numbers for one table by accident
   and the wrong ones for every other table.
3. With h[3] = 1.0 and every other tap 0, the formula gives y[n] = x[n-3]:
   the first three output beats are 0 (the history is empty after reset) and
   beat n carries input sample n-3. The output is NOT the input of the same
   beat. Say this in "notes".
4. Complex multiply: the real part SUBTRACTS, `xi*hr - xq*hi`; the imaginary
   part adds, `xi*hi + xq*hr`. Four products per tap, never two.
5. The sum of the products has C_F fraction bits more than a sample. Add all
   nine taps at full width first, then shift back by C_F ONCE, then saturate
   to 12 bits (row s7). Saturating before the shift, shifting each product
   before the sum, or cutting bits with a slice gives wrong numbers.

The first entry of "notes" for this design:

    stage map:
    s1: i_s1 q_s1 valid_pipe(0)   <- inputs
    s2: x0_i_s2 .. x8_i_s2 x0_q_s2 .. x8_q_s2 valid_pipe(1)   <- s1 (history chain, reset to 0)
    s3: prr0_s3 .. prr8_s3 pqi0_s3 .. pqi8_s3 pri0_s3 .. pri8_s3 pqr0_s3 .. pqr8_s3 valid_pipe(2)   <- s2
    s4: ti0_s4 .. ti8_s4 tq0_s4 .. tq8_s4 valid_pipe(3)   <- s3
    s5: ai0_s5 ai1_s5 ai2_s5 aq0_s5 aq1_s5 aq2_s5 valid_pipe(4)   <- s4
    s6: acc_i_s6 acc_q_s6 valid_pipe(5)   <- s5
    s7: y_i_s7 y_q_s7 valid_pipe(6)   <- s6 (OUTPUT ROW, the last row)
    latency L = 7 (sample n on s_axis_tdata -> y[n] on m_axis_tdata 7 clocks later)

What each row does (one kind of work per row):

    s2  history             x0 = x[n] .. x8 = x[n-8], moved only when a real sample arrives
    s3  multiply            4 products per tap: xi*hr, xq*hi, xi*hi, xq*hr
    s4  add / subtract      one complex result per tap: ti = xi*hr - xq*hi, tq = xi*hi + xq*hr
    s5  add                 the nine taps three at a time
    s6  add                 the full sum, plus HALF for rounding
    s7  shift, saturate     shift back by C_F, limit to 12 bits

The code:

```vhdl
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity equalizer is
  port (
    aclk          : in  std_logic;
    aresetn       : in  std_logic;
    s_axis_tvalid : in  std_logic;
    s_axis_tready : out std_logic;
    s_axis_tdata  : in  std_logic_vector(23 downto 0);
    m_axis_tvalid : out std_logic;
    m_axis_tdata  : out std_logic_vector(23 downto 0)
  );
end entity equalizer;

architecture rtl of equalizer is
  constant I_W   : integer := 12;              -- one sample, I or Q, Q1.11
  constant C_W   : integer := 16;              -- one coefficient, real or imaginary part, Q2.14
  constant C_F   : integer := 14;              -- fraction bits of a coefficient: 1.0 = 2**14 = 16384
  constant P_W   : integer := I_W + C_W;       -- sample * coefficient
  constant T_W   : integer := P_W + 1;         -- one tap: two products added
  constant A_W   : integer := T_W + 2;         -- three taps added
  constant ACC_W : integer := A_W + 2;         -- all nine taps added, plus the rounding constant
  constant HALF  : signed(ACC_W-1 downto 0) := shift_left(to_signed(1, ACC_W), C_F - 1);   -- 0.5 output LSB

  -- the spec's coefficient table, h[k] = Hk_RE + j*Hk_IM, each value * 2**C_F
  constant H0_RE : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H0_IM : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H1_RE : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H1_IM : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H2_RE : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H2_IM : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H3_RE : signed(C_W-1 downto 0) := to_signed(16384, C_W);
  constant H3_IM : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H4_RE : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H4_IM : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H5_RE : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H5_IM : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H6_RE : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H6_IM : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H7_RE : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H7_IM : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H8_RE : signed(C_W-1 downto 0) := to_signed(0, C_W);
  constant H8_IM : signed(C_W-1 downto 0) := to_signed(0, C_W);

  signal rst        : std_logic;
  signal advance    : std_logic;
  signal valid_pipe : std_logic_vector(6 downto 0);

  signal i_s1, q_s1 : signed(I_W-1 downto 0);

  signal x0_i_s2, x1_i_s2, x2_i_s2, x3_i_s2, x4_i_s2, x5_i_s2, x6_i_s2, x7_i_s2, x8_i_s2 : signed(I_W-1 downto 0);
  signal x0_q_s2, x1_q_s2, x2_q_s2, x3_q_s2, x4_q_s2, x5_q_s2, x6_q_s2, x7_q_s2, x8_q_s2 : signed(I_W-1 downto 0);

  signal prr0_s3, prr1_s3, prr2_s3, prr3_s3, prr4_s3, prr5_s3, prr6_s3, prr7_s3, prr8_s3 : signed(P_W-1 downto 0);
  signal pqi0_s3, pqi1_s3, pqi2_s3, pqi3_s3, pqi4_s3, pqi5_s3, pqi6_s3, pqi7_s3, pqi8_s3 : signed(P_W-1 downto 0);
  signal pri0_s3, pri1_s3, pri2_s3, pri3_s3, pri4_s3, pri5_s3, pri6_s3, pri7_s3, pri8_s3 : signed(P_W-1 downto 0);
  signal pqr0_s3, pqr1_s3, pqr2_s3, pqr3_s3, pqr4_s3, pqr5_s3, pqr6_s3, pqr7_s3, pqr8_s3 : signed(P_W-1 downto 0);

  signal ti0_s4, ti1_s4, ti2_s4, ti3_s4, ti4_s4, ti5_s4, ti6_s4, ti7_s4, ti8_s4 : signed(T_W-1 downto 0);
  signal tq0_s4, tq1_s4, tq2_s4, tq3_s4, tq4_s4, tq5_s4, tq6_s4, tq7_s4, tq8_s4 : signed(T_W-1 downto 0);

  signal ai0_s5, ai1_s5, ai2_s5, aq0_s5, aq1_s5, aq2_s5 : signed(A_W-1 downto 0);

  signal acc_i_s6, acc_q_s6 : signed(ACC_W-1 downto 0);

  signal y_i_s7, y_q_s7 : signed(I_W-1 downto 0);

  signal m_axis_tvalid_i : std_logic;

  -- the scaled-back sum limited to the 12-bit Q1.11 range
  function sat12(x : signed(ACC_W-1 downto 0)) return signed is
  begin
    if x > 2047 then
      return to_signed(2047, I_W);
    elsif x < -2048 then
      return to_signed(-2048, I_W);
    else
      return resize(x, I_W);
    end if;
  end function;

begin
  rst             <= not aresetn;
  advance         <= '1';                                -- no m_axis_tready port: the rows move on EVERY clock
  s_axis_tready   <= '1';
  m_axis_tvalid_i <= valid_pipe(6);                      -- the last row's bit
  m_axis_tvalid   <= m_axis_tvalid_i;
  m_axis_tdata    <= std_logic_vector(y_i_s7) & std_logic_vector(y_q_s7);   -- I is the HIGH half

  p_valid : process(aclk)
  begin
    if rising_edge(aclk) then
      if rst = '1' then
        valid_pipe <= (others => '0');
      elsif advance = '1' then
        valid_pipe(0) <= s_axis_tvalid;
        valid_pipe(1) <= valid_pipe(0);
        valid_pipe(2) <= valid_pipe(1);
        valid_pipe(3) <= valid_pipe(2);
        valid_pipe(4) <= valid_pipe(3);
        valid_pipe(5) <= valid_pipe(4);
        valid_pipe(6) <= valid_pipe(5);
      end if;
    end if;
  end process p_valid;

  -- s1: split the input word. I is the HIGH half, Q the LOW half.
  p_s1 : process(aclk)
  begin
    if rising_edge(aclk) then
      if advance = '1' then
        i_s1 <= signed(s_axis_tdata(23 downto 12));
        q_s1 <= signed(s_axis_tdata(11 downto 0));
      end if;
    end if;
  end process p_s1;

  -- s2: the last nine samples side by side: xK = x[n-K]. Reset to 0, and moved only when the
  -- row above holds a real sample (valid_pipe(0)), so a clock without input does not shift it.
  p_s2 : process(aclk)
  begin
    if rising_edge(aclk) then
      if rst = '1' then
        x0_i_s2 <= (others => '0');
        x1_i_s2 <= (others => '0');
        x2_i_s2 <= (others => '0');
        x3_i_s2 <= (others => '0');
        x4_i_s2 <= (others => '0');
        x5_i_s2 <= (others => '0');
        x6_i_s2 <= (others => '0');
        x7_i_s2 <= (others => '0');
        x8_i_s2 <= (others => '0');
        x0_q_s2 <= (others => '0');
        x1_q_s2 <= (others => '0');
        x2_q_s2 <= (others => '0');
        x3_q_s2 <= (others => '0');
        x4_q_s2 <= (others => '0');
        x5_q_s2 <= (others => '0');
        x6_q_s2 <= (others => '0');
        x7_q_s2 <= (others => '0');
        x8_q_s2 <= (others => '0');
      elsif advance = '1' and valid_pipe(0) = '1' then
        x0_i_s2 <= i_s1;
        x1_i_s2 <= x0_i_s2;
        x2_i_s2 <= x1_i_s2;
        x3_i_s2 <= x2_i_s2;
        x4_i_s2 <= x3_i_s2;
        x5_i_s2 <= x4_i_s2;
        x6_i_s2 <= x5_i_s2;
        x7_i_s2 <= x6_i_s2;
        x8_i_s2 <= x7_i_s2;
        x0_q_s2 <= q_s1;
        x1_q_s2 <= x0_q_s2;
        x2_q_s2 <= x1_q_s2;
        x3_q_s2 <= x2_q_s2;
        x4_q_s2 <= x3_q_s2;
        x5_q_s2 <= x4_q_s2;
        x6_q_s2 <= x5_q_s2;
        x7_q_s2 <= x6_q_s2;
        x8_q_s2 <= x7_q_s2;
      end if;
    end if;
  end process p_s2;

  -- s3: the four products of every tap.  h[k]*x[n-k] = (hr + j*hi)*(xi + j*xq)
  --   real part      = xi*hr - xq*hi      (prr - pqi)
  --   imaginary part = xi*hi + xq*hr      (pri + pqr)
  p_s3 : process(aclk)
  begin
    if rising_edge(aclk) then
      if advance = '1' then
        prr0_s3 <= x0_i_s2 * H0_RE;
        pqi0_s3 <= x0_q_s2 * H0_IM;
        pri0_s3 <= x0_i_s2 * H0_IM;
        pqr0_s3 <= x0_q_s2 * H0_RE;
        prr1_s3 <= x1_i_s2 * H1_RE;
        pqi1_s3 <= x1_q_s2 * H1_IM;
        pri1_s3 <= x1_i_s2 * H1_IM;
        pqr1_s3 <= x1_q_s2 * H1_RE;
        prr2_s3 <= x2_i_s2 * H2_RE;
        pqi2_s3 <= x2_q_s2 * H2_IM;
        pri2_s3 <= x2_i_s2 * H2_IM;
        pqr2_s3 <= x2_q_s2 * H2_RE;
        prr3_s3 <= x3_i_s2 * H3_RE;
        pqi3_s3 <= x3_q_s2 * H3_IM;
        pri3_s3 <= x3_i_s2 * H3_IM;
        pqr3_s3 <= x3_q_s2 * H3_RE;
        prr4_s3 <= x4_i_s2 * H4_RE;
        pqi4_s3 <= x4_q_s2 * H4_IM;
        pri4_s3 <= x4_i_s2 * H4_IM;
        pqr4_s3 <= x4_q_s2 * H4_RE;
        prr5_s3 <= x5_i_s2 * H5_RE;
        pqi5_s3 <= x5_q_s2 * H5_IM;
        pri5_s3 <= x5_i_s2 * H5_IM;
        pqr5_s3 <= x5_q_s2 * H5_RE;
        prr6_s3 <= x6_i_s2 * H6_RE;
        pqi6_s3 <= x6_q_s2 * H6_IM;
        pri6_s3 <= x6_i_s2 * H6_IM;
        pqr6_s3 <= x6_q_s2 * H6_RE;
        prr7_s3 <= x7_i_s2 * H7_RE;
        pqi7_s3 <= x7_q_s2 * H7_IM;
        pri7_s3 <= x7_i_s2 * H7_IM;
        pqr7_s3 <= x7_q_s2 * H7_RE;
        prr8_s3 <= x8_i_s2 * H8_RE;
        pqi8_s3 <= x8_q_s2 * H8_IM;
        pri8_s3 <= x8_i_s2 * H8_IM;
        pqr8_s3 <= x8_q_s2 * H8_RE;
      end if;
    end if;
  end process p_s3;

  -- s4: one complex result per tap. The real part SUBTRACTS (j*j = -1), the imaginary part adds.
  p_s4 : process(aclk)
  begin
    if rising_edge(aclk) then
      if advance = '1' then
        ti0_s4 <= resize(prr0_s3, T_W) - resize(pqi0_s3, T_W);
        ti1_s4 <= resize(prr1_s3, T_W) - resize(pqi1_s3, T_W);
        ti2_s4 <= resize(prr2_s3, T_W) - resize(pqi2_s3, T_W);
        ti3_s4 <= resize(prr3_s3, T_W) - resize(pqi3_s3, T_W);
        ti4_s4 <= resize(prr4_s3, T_W) - resize(pqi4_s3, T_W);
        ti5_s4 <= resize(prr5_s3, T_W) - resize(pqi5_s3, T_W);
        ti6_s4 <= resize(prr6_s3, T_W) - resize(pqi6_s3, T_W);
        ti7_s4 <= resize(prr7_s3, T_W) - resize(pqi7_s3, T_W);
        ti8_s4 <= resize(prr8_s3, T_W) - resize(pqi8_s3, T_W);
        tq0_s4 <= resize(pri0_s3, T_W) + resize(pqr0_s3, T_W);
        tq1_s4 <= resize(pri1_s3, T_W) + resize(pqr1_s3, T_W);
        tq2_s4 <= resize(pri2_s3, T_W) + resize(pqr2_s3, T_W);
        tq3_s4 <= resize(pri3_s3, T_W) + resize(pqr3_s3, T_W);
        tq4_s4 <= resize(pri4_s3, T_W) + resize(pqr4_s3, T_W);
        tq5_s4 <= resize(pri5_s3, T_W) + resize(pqr5_s3, T_W);
        tq6_s4 <= resize(pri6_s3, T_W) + resize(pqr6_s3, T_W);
        tq7_s4 <= resize(pri7_s3, T_W) + resize(pqr7_s3, T_W);
        tq8_s4 <= resize(pri8_s3, T_W) + resize(pqr8_s3, T_W);
      end if;
    end if;
  end process p_s4;

  -- s5: the nine taps added three at a time
  p_s5 : process(aclk)
  begin
    if rising_edge(aclk) then
      if advance = '1' then
        ai0_s5 <= resize(ti0_s4, A_W) + resize(ti1_s4, A_W) + resize(ti2_s4, A_W);
        ai1_s5 <= resize(ti3_s4, A_W) + resize(ti4_s4, A_W) + resize(ti5_s4, A_W);
        ai2_s5 <= resize(ti6_s4, A_W) + resize(ti7_s4, A_W) + resize(ti8_s4, A_W);
        aq0_s5 <= resize(tq0_s4, A_W) + resize(tq1_s4, A_W) + resize(tq2_s4, A_W);
        aq1_s5 <= resize(tq3_s4, A_W) + resize(tq4_s4, A_W) + resize(tq5_s4, A_W);
        aq2_s5 <= resize(tq6_s4, A_W) + resize(tq7_s4, A_W) + resize(tq8_s4, A_W);
      end if;
    end if;
  end process p_s5;

  -- s6: the full sum of nine taps, plus HALF so that the shift in s7 rounds to the nearest value
  p_s6 : process(aclk)
  begin
    if rising_edge(aclk) then
      if advance = '1' then
        acc_i_s6 <= resize(ai0_s5, ACC_W) + resize(ai1_s5, ACC_W) + resize(ai2_s5, ACC_W) + HALF;
        acc_q_s6 <= resize(aq0_s5, ACC_W) + resize(aq1_s5, ACC_W) + resize(aq2_s5, ACC_W) + HALF;
      end if;
    end if;
  end process p_s6;

  -- s7 (OUTPUT ROW): the sum has C_F fraction bits more than a sample, so shift back by C_F,
  -- THEN saturate to 12 bits. Saturating before the shift, or cutting bits with a slice, is wrong.
  p_s7 : process(aclk)
  begin
    if rising_edge(aclk) then
      if advance = '1' then
        y_i_s7 <= sat12(shift_right(acc_i_s6, C_F));
        y_q_s7 <= sat12(shift_right(acc_q_s6, C_F));
      end if;
    end if;
  end process p_s7;

end architecture rtl;
```
