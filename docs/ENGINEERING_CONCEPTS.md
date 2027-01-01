# Engineering concepts (Roman Urdu)

Har hissa batata hai ke concept kya hai aur code mein kahan hai.

## 1. Sampling theorem

Awaaz ko computer mein rakhne ke liye har second mein kai dafa naapa jata hai. Agar signal
ki sab se unchi frequency `f_max` ho to sampling rate `f_s > 2 f_max` honi chahiye. Warna
unchi frequency ghalat, neechi frequency ban kar nazar aati hai. Isay **aliasing** kehte hain.

Whisper `f_s = 16000 Hz` leta hai, is liye hum 8000 Hz tak ki awaaz rakh sakte hain. Baat
samajhne ke liye zaroori awaazein zyada tar is range mein hoti hain. Sampling rate kam karne
se pehle 8000 Hz se upar ka hissa filter karna parta hai.

Code: `audio/preprocessing.py`, `resample`

## 2. DC offset aur normalization

- **DC offset:** agar waveform zero se upar ya neeche khisak jaye to average nikaal dete hain:
  `y[n] = x[n] - mean(x)`
- **Peak normalization:** awaaz ko itna barhate hain ke peak -1 dBFS ho:
  `y[n] = x[n] * 10^(-1/20) / max|x|`. Is se shor bhi utna hi barhta hai, is liye SNR behtar
  nahi hota.
- **Clipping:** bohat unchi awaaz ka upar ka hissa kat jata hai. Kata hua hissa wapas nahi
  aata, is liye app sirf batati hai ke kitne samples clip hue.

## 3. Digital filtering (Butterworth high-pass)

Pankhe aur table ki neechi thartharahat zyada tar 80 Hz se neeche hoti hai. High-pass filter
neechi frequency kam karta hai aur unchi guzarne deta hai:

`|H(f)| = 1 / sqrt(1 + (f_c / f)^(2N))`, jahan `f_c = 80 Hz` aur `N = 4`

Yeh analog formula hai. Digital filter isi ke bohat qareeb hota hai.

- `f = 80 Hz` par gain `1/sqrt(2)`, yani -3 dB
- 80 Hz se kaafi neeche, frequency aadhi hone par taqreeban 24 dB ki kami (order x 6 dB)
- Butterworth ka passband hamwaar hota hai, yani us mein ripple nahi hoti

Filter second-order sections (SOS) mein chalta hai, kyunke yeh numerically zyada stable hai.
50 Hz ki bijli wali hum kam hoti hai, lekin us ke harmonics (100, 150 Hz) rehte hain.

Code: `design_highpass`, `highpass_filter`

## 4. FFT aur spectrogram

FFT batata hai ke signal mein kaun si frequency kitni hai:

`X[k] = sum x[n] e^(-j 2 pi k n / N)`, aur frequency ka faasla `f_s / N`

Hann window kinaron ko naram karti hai, jis se **spectral leakage** kam hoti hai.
Spectrogram chhote hisson ka FFT hai, is liye waqt ke saath frequency ka badalna dikhata hai.
Chhoti window waqt achha batati hai, lambi window frequency achhi batati hai.

Code: `frequency_spectrum`, `audio/visualization.py`

## 5. Noise reduction (spectral subtraction)

App sab se khamosh 10% hisson se shor ka andaza lagati hai, phir har frequency ka gain:

`G = max(1 - 1.5 |N| / |X|, 0.1)`

Yeh pankhe jaise musalsal shor ke liye hai. Yeh awaaz ko kharab bhi kar sakta hai, is liye
filter ke saath aur baghair, dono WER naapein.

Code: `audio/noise_reduction.py`

## 6. SNR

`SNR(dB) = 10 log10(P_signal / P_noise)`

- 0 dB: awaaz aur shor ki power barabar
- 20 dB: awaaz ki power 100 guna

Asal meeting mein saaf signal alag se maloom nahi hota, is liye app SNR sirf tab batati hai
jab reference maujood ho. Research mein hum khud naapa hua shor milate hain.

Code: `snr_db`, `add_noise`

## 7. Speech recognition

Whisper audio ko log-Mel spectrogram mein badalta hai. Encoder us se features banata hai aur
decoder ek ek token kar ke text likhta hai. App Faster-Whisper ko CPU par INT8 mein chalati
hai, jis se memory kam lagti hai. Shor, naam aur mili-juli zabaan par ghaltiyan ho sakti hain.

Code: `speech/transcriber.py`

## 8. NLP aur keyword matching

Pehle text ko normalize karte hain, maslan Arabic `ي` aur Urdu `ی` ko ek jaisa. Phir exact
match dekhte hain, aur phir fuzzy match, jo milte julte hijje pakarta hai.

**Lafz milna faisle ka saboot nahi.** "Approval ke baad bhejna" mein "approval" hai, magar
approval hui nahi.

Code: `dictionary/`

## 9. LLM summarization

LLM transcript parh kar tay shuda JSON fields mein minutes likhta hai. Har point ke saath
segment number dena zaroori hai. Lambi meeting overlap wale hisson mein jati hai. LLM ghalat
baat bhi yaqeen se likh sakta hai, is liye:

1. Verifier dekhta hai ke segment maujood hai. Is se matlab ka sahi hona sabit nahi hota.
2. Insaan har point ko confirm ya reject karta hai.

Code: `ai/`

## 10. Supabase database

Supabase PostgreSQL database hai. Har row mein `user_id` hai, aur **Row Level Security** ka
usool `auth.uid() = user_id` hai, taake user sirf apna data dekhe. Foreign keys meeting,
segments aur evidence ko jorti hain. App mein service role key nahi, kyunke woh RLS ko bypass
karti hai.

Code: `database/schema.sql`

## 11. Evaluation metrics

- `WER = (S + D + I) / N`: badle, chhoote aur zyada lafz, reference ke lafzon par taqseem.
  Yeh 100% se zyada bhi ho sakta hai.
- `Precision = TP / (TP + FP)`: jo nikala us mein se kitna sahi tha
- `Recall = TP / (TP + FN)`: jo nikalna tha us mein se kitna mila
- `F1 = 2TP / (2TP + FP + FN)`: dono ka mila hua score

Misaal (farzi adad): 10 asal actions, app ne 8 nikale, 6 sahi. Precision 75%, recall 60%,
F1 = 12/18 = 67%.

Code: `research/metrics.py`
