## 1. The visit
I'd send the technician to S07. The maintenance log for 26th March 2025 says the old anemometer cups were cracked and were replaced with a different brand of anemometer on the same port. In the data the wind drops at 15:40 UTC that day (2.3 to 0.3 km/h) while the neighbours are still reading about 1.5 to 4.5 km/h. Over the days after that, S07 reads only about 0.27 to 0.28 of what the other stations read (it was about 1.04 before). That points to a calibration or scale problem, but I don't know the cause yet.

- First check the logger's setting for that wind input (the conversion from sensor pulses to km/h). A different brand on the same port could simply need a different setting, and that takes a couple of minutes.
- If the setting looks right, check the cups spin freely even in very light wind, then compare the sensor with a good hand-held wind meter.
- Why not S06: its clock is 6 hours behind after 24th March, but I can fix that from the data by adding 6 hours. The S07 problem can't be solved from the data, so someone has to go to the sensor. (S06 times in my notes are corrected times: the 15:40 UTC reading is the row stamped 09:40 in the original file.)

## 2. My least certain call
My least certain call is S07 wind: whether to exclude it (what flags.csv says) or to correct it. For now I exclude it and apply no correction.

- For correcting: the drop starts right when the anemometer was swapped and then stays low, so it looks like a scale change. Dividing by the ratio would give roughly x3.5 to x3.7 (my own estimate from comparing before and after; I could not reproduce my earlier 3.26, so I'm not using it).
- Against: the ratio is not the same at every wind speed, the daily ratio after the swap ranges from about 0.19 to 0.37, and even before the swap the daily ratio jumped around (0.4 to 1.7). The sensor also never reads above 14.4 km/h. One multiplier would not be right for all conditions, and I don't know the cause. It might be a logger setting, not the sensor.
- What would settle it: a side-by-side test of the new anemometer against a trusted hand-held meter in the same wind, plus a look at the logger setting. If the setting is wrong, the old data could be corrected exactly; if not, it stays excluded.

## 3. Where the AI was wrong
- The checker (written with AI help) starts the S07 wind flag at 14:00 on 26 March. I opened S07.csv and the wind goes from 2.3 at 15:30 to 0.3 at 15:40, and the readings between 14:00 and 15:30 look normal compared with the neighbours. So the start was about 1 hour 40 minutes too early, and I think the way it finds the start (looking ahead several hours) pulls in later low readings. I have not changed the checker's rule yet, so flags.csv still shows 14:00.

## 4. Next year
At 500 stations I wouldn't compare every station with every other one. I'd compare each station only with a handful of nearby stations of similar height and climate, and require a minimum number of good neighbours. If the neighbours disagree I'd mark it "not sure" rather than "faulty". Even in this small pack 5 of 19 rows in flags.csv are "keep" rows, so at 500 stations those would bury the real problems. I'd drop most of them, merge repeated alerts about the same problem into one, and sort by how serious and how sure it is. I would not automate uncertain fixes like the S07 wind or a pressure offset. A person would confirm those and every change would be logged.

## 5. By hand
S04 lon: 105.146
Earth rotates 360 degrees in 24 hours so that's 360/24 = 15 degrees per hour.
60/15 = 4 minutes per degree
So, 105.146 x 4 = 420.6 min = 7 hr 1 min

At 0 degrees longitude the sun is at 12:00.
Adding 7hr 1min to 12 PM: 12:00 + 7hr 1min = 19hr 1min

On 20th March the real sun is approximately 7 minutes behind a perfect clock so noon is 7 minutes late.
Therefore, 19hr 1min + 7min = 19hr 8min

The highest ghi_wm2 I got was 830 on 20th March at 19:40, roughly 32 minutes from the calculated time.

West of 0 degrees the sun is at its highest later than 12:00 so I add the time. The answer is approximately 19:08 UTC.
