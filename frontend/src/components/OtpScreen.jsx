import { useState } from 'react';
import { verifyOtp } from '../api.js';

export default function OtpScreen({ username, onBack, onVerified }) {
  const [otp, setOtp] = useState('');
  const [message, setMessage] = useState('');

  const handleVerify = async (event) => {
    event.preventDefault();
    const trimmedOtp = otp.trim();

    if (!username) {
      setMessage('Account username is missing. Go back and try again.');
      return;
    }
    if (!/^\d{4}$/.test(trimmedOtp)) {
      setMessage('Enter the 4-digit OTP.');
      return;
    }

    try {
      const { ok, data } = await verifyOtp(username, trimmedOtp);
      if (ok && data.verification === 'success') {
        setOtp('');
        onVerified(username);
      } else {
        setMessage(data.otp_status || data.error || 'OTP verification failed.');
      }
    } catch {
      setMessage('Server error or connection failed.');
    }
  };

  return (
    <div className="container" id="otp-container">
      <h2>Verify Your Account</h2>
      <p className="subtitle">
        Enter the 4-digit code sent to the email for{' '}
        <strong id="otp-username">{username}</strong>.
      </p>

      <form onSubmit={handleVerify} noValidate>
        <input
          type="text"
          id="signup-otp"
          placeholder="0000"
          inputMode="numeric"
          maxLength={4}
          autoComplete="one-time-code"
          style={{ textAlign: 'center', letterSpacing: '6px', fontSize: '18px' }}
          value={otp}
          onChange={(event) => setOtp(event.target.value)}
        />
        <button className="submit-btn" type="submit">
          Verify Account
        </button>
        <button className="submit-btn secondary-btn" type="button" onClick={onBack}>
          Back
        </button>
      </form>

      <div id="otp-message">{message}</div>
    </div>
  );
}
