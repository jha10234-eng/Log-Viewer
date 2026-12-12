import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from pymavlink import mavutil
import tempfile

st.set_page_config(page_title="Drone Flight Log Viewer", layout="wide")
st.title("Drone .BIN Flight Log Viewer (100% Accurate Report)")

uploaded_file = st.file_uploader("Apni Drone ki (.BIN) file upload karein", type=["bin", "BIN"])

if uploaded_file is not None:
    if st.session_state.get("fname") != uploaded_file.name:
        with st.spinner("BIN file ka sahi data nikala ja raha hai..."):
            with tempfile.NamedTemporaryFile(delete=False, suffix=".BIN") as tmp:
                tmp.write(uploaded_file.read())
                tmp_path = tmp.name

            mlog = mavutil.mavlink_connection(tmp_path)
            gps, bat, vibe, rcou, esc, crashes = [], [], [], [], [], []
            motors_running = False

            while True:
                msg = mlog.recv_match(type=['GPS', 'BAT', 'VIBE', 'RCOU', 'ESC', 'ATT', 'ERR', 'EV'])
                if msg is None:
                    break
                mtype = msg.get_type()
                t = round(float(getattr(msg, 'TimeUS', 0) / 1e6), 1)

                if mtype == 'RCOU':
                    c1 = int(getattr(msg, 'C1', 0))
                    motors_running = (c1 > 1150)
                    rcou.append({'t': t, 'M1': c1, 'M2': int(getattr(msg, 'C2', 0)), 'M3': int(getattr(msg, 'C3', 0)), 'M4': int(getattr(msg, 'C4', 0)), 'M5': int(getattr(msg, 'C5', 0)), 'M6': int(getattr(msg, 'C6', 0))})

                elif mtype == 'GPS' and getattr(msg, 'Status', 0) >= 3:
                    gps.append({'t': t, 'lat': float(msg.Lat), 'lon': float(msg.Lng), 'alt': float(msg.Alt), 'spd': float(msg.Spd), 'flying': motors_running})

                elif mtype == 'BAT' and getattr(msg, 'Instance', 0) == 0:
                    v = float(getattr(msg, 'Volt', 0))
                    c = float(getattr(msg, 'Curr', 0))
                    if v > 30.0:
                        bat.append({'t': t, 'v': v, 'c': c, 'flying': motors_running})

                elif mtype == 'VIBE':
                    vibe.append({'t': t, 'x': float(msg.VibeX), 'y': float(msg.VibeY), 'z': float(msg.VibeZ)})

                elif mtype == 'ATT' and motors_running:
                    r, p = float(msg.Roll), float(msg.Pitch)
                    if abs(r) > 75 or abs(p) > 75:
                        crashes.append(f"Time {t}s: Hawa mein drone palat gaya (Roll {r:.0f} deg, Pitch {p:.0f} deg)")

                elif mtype == 'ESC':
                    esc.append({'t': t, 'm': f"Motor {int(getattr(msg, 'Instance', 0))+1}", 'rpm': int(getattr(msg, 'RPM', 0))})

                elif mtype == 'ERR' and int(getattr(msg, 'Subsys', 0)) == 12:
                    crashes.append(f"Time {t}s: ArduPilot Crash Check Triggered (Code {msg.ECode})")

            st.session_state.data = (pd.DataFrame(gps), pd.DataFrame(bat), pd.DataFrame(vibe), pd.DataFrame(rcou), pd.DataFrame(esc), list(dict.fromkeys(crashes)))
            st.session_state.fname = uploaded_file.name

    df_gps, df_bat, df_vibe, df_rcou, df_esc, crashes = st.session_state.data

    st.subheader("1. Asli Drone Crash & Flight Report")
    if crashes:
        st.error("CRASH DETECTED! Is flight mein asli crash ya emergency impact hua hai:")
        for c in crashes[:5]:
            st.write(f"- {c}")
    else:
        st.success("SAFE FLIGHT (Koi Crash Nahi Hua): Sabhi udaanein surakshit rahin.")

    if not df_gps.empty:
        c1, c2, c3, c4 = st.columns(4)
        flying_gps = df_gps[df_gps['flying'] == True]
        if not flying_gps.empty:
            # Jitne seconds motors 1150 PWM se upar chali, wahi asli flying time hai
            fly_secs = int(flying_gps['t'].nunique() * 0.2) if len(flying_gps) > 100 else int(flying_gps['t'].max() - flying_gps['t'].min())
            c1.metric("Asli Udne Ka Samay (Motors On)", f"{fly_secs // 60}m {fly_secs % 60}s")
        else:
            dur = int(df_gps['t'].max() - df_gps['t'].min())
            c1.metric("Total Log Time", f"{dur // 60}m {dur % 60}s")

        c2.metric("Max Height", f"{(df_gps['alt'].max() - df_gps['alt'].min()):.1f} m")
        c3.metric("Top Speed", f"{df_gps['spd'].max():.1f} m/s")

        if not df_bat.empty:
            fly_bat = df_bat[df_bat['flying'] == True]
            use_b = fly_bat if not fly_bat.empty else df_bat
            st_v = use_b['v'].iloc[0]
            end_v = use_b['v'].iloc[-1]
            min_v = use_b['v'].min()
            c4.metric("12S Battery Voltage (Start -> End)", f"{st_v:.1f}V -> {end_v:.1f}V (Min: {min_v:.1f}V)")

    st.subheader("2. Smooth Drone Playback (Bina Screen Blink Ke)")
    if not df_gps.empty:
        col1, col2 = st.columns(2)
        m_style = col1.selectbox("Map Graphics", ["Street Map (Sadak)", "Satellite View (Khet)"])
        spd_opt = col2.selectbox("Playback Speed", ["0.5x (Slow)", "1x (Normal)", "2x (Fast)", "5x (Super Fast)"], index=1)
        fdur = {"0.5x (Slow)": 200, "1x (Normal)": 80, "2x (Fast)": 30, "5x (Super Fast)": 10}[spd_opt]

        step = max(1, len(df_gps) // 100)
        dfp = df_gps.iloc[::step].reset_index(drop=True)
        lats, lons, ts = dfp['lat'].tolist(), dfp['lon'].tolist(), dfp['t'].tolist()

        frames = [go.Frame(data=[go.Scattermap(lat=lats, lon=lons, mode="lines", line=dict(width=3, color="blue")), go.Scattermap(lat=lats[:k+1], lon=lons[:k+1], mode="lines", line=dict(width=5, color="#00CC00")), go.Scattermap(lat=[lats[k]], lon=[lons[k]], mode="markers", marker=dict(size=16, color="red"))], name=str(ts[k])) for k in range(len(dfp))]

        if m_style == "Satellite View (Khet)":
            tile = "https://arcgisonline.com{z}/{y}/{x}"
            mcfg = dict(style="white-bg", layers=[{"below": "traces", "sourcetype": "raster", "source": [tile]}], center=dict(lat=float(df_gps['lat'].mean()), lon=float(df_gps['lon'].mean())), zoom=16)
        else:
            mcfg = dict(style="open-street-map", center=dict(lat=float(df_gps['lat'].mean()), lon=float(df_gps['lon'].mean())), zoom=16)

        fig_p = go.Figure(
            data=[go.Scattermap(lat=lats, lon=lons, mode="lines", line=dict(width=3, color="blue"), name="Rasta"), go.Scattermap(lat=[lats[0]], lon=[lons[0]], mode="lines", line=dict(width=5, color="#00CC00"), name="Uda Rasta"), go.Scattermap(lat=[lats[0]], lon=[lons[0]], mode="markers", marker=dict(size=16, color="red"), name="Drone")],
            layout=go.Layout(map=mcfg, height=480, margin=dict(l=0, r=0, t=0, b=0), updatemenus=[dict(type="buttons", showactive=False, x=0.02, y=0.05, buttons=[dict(label="Play", method="animate", args=[None, dict(frame=dict(duration=fdur, redraw=True), fromcurrent=True, transition=dict(duration=0))]), dict(label="Pause", method="animate", args=[[None], dict(frame=dict(duration=0, redraw=False), mode="immediate")])])], sliders=[dict(steps=[dict(method="animate", args=[[str(ts[k])], dict(mode="immediate", frame=dict(duration=0, redraw=True))], label=f"{ts[k]}s") for k in range(0, len(dfp), max(1, len(dfp)//20))], x=0.15, y=0.05, len=0.8)]),
            frames=frames
        )
        st.plotly_chart(fig_p, use_container_width=True)

    st.subheader("3. 3D Flight Path Graphics")
    if not df_gps.empty:
        ralt = (df_gps['alt'] - df_gps['alt'].min()).tolist()
        fig3d = go.Figure(data=[go.Scatter3d(x=df_gps['lon'].tolist(), y=df_gps['lat'].tolist(), z=ralt, mode='lines', line=dict(color=ralt, colorscale='Turbo', width=5))])
        fig3d.update_layout(scene=dict(xaxis_title="Lon", yaxis_title="Lat", zaxis_title="Height (m)"), height=420, margin=dict(l=0, r=0, t=0, b=0))
        st.plotly_chart(fig3d, use_container_width=True)

    st.subheader("4. 12S Main Battery Voltage (V) & Current Load (A)")
    if not df_bat.empty:
        fig_b = make_subplots(specs=[[{"secondary_y": True}]])
        fig_b.add_trace(go.Scatter(x=df_bat['t'].tolist(), y=df_bat['v'].tolist(), name="12S Voltage (V)", line=dict(color="green", width=2.5)), secondary_y=False)
        fig_b.add_trace(go.Scatter(x=df_bat['t'].tolist(), y=df_bat['c'].tolist(), name="Current (A)", line=dict(color="red", width=2)), secondary_y=True)
        fig_b.update_layout(height=340, hovermode="x unified")
        st.plotly_chart(fig_b, use_container_width=True)

    st.subheader("5. Har Motor Ka RPM (Motor 1 - Motor 6)")
    if not df_esc.empty and df_esc['rpm'].max() > 0:
        fig_r = go.Figure()
        for mn in sorted(df_esc['m'].unique()):
            dm = df_esc[df_esc['m'] == mn]
            fig_r.add_trace(go.Scatter(x=dm['t'].tolist(), y=dm['rpm'].tolist(), name=mn))
        fig_r.update_layout(height=340, yaxis_title="RPM", hovermode="x unified")
        st.plotly_chart(fig_r, use_container_width=True)
    elif not df_rcou.empty:
        fig_r = go.Figure()
        for m in ['M1', 'M2', 'M3', 'M4', 'M5', 'M6']:
            if df_rcou[m].max() > 1050:
                fig_r.add_trace(go.Scatter(x=df_rcou['t'].tolist(), y=((df_rcou[m]-1000).clip(0,1000)*6.5).tolist(), name=f"{m} RPM"))
        fig_r.update_layout(title="Estimated Motor RPM (from PWM)", height=340, yaxis_title="RPM", hovermode="x unified")
        st.plotly_chart(fig_r, use_container_width=True)

    st.subheader("6. Drone Vibration Levels (X, Y, Z)")
    if not df_vibe.empty:
        fig_v = go.Figure()
        for ax in ['x', 'y', 'z']:
            fig_v.add_trace(go.Scatter(x=df_vibe['t'].tolist(), y=df_vibe[ax].tolist(), name=f"Vibe {ax.upper()}"))
        fig_v.update_layout(height=340, hovermode="x unified")
        st.plotly_chart(fig_v, use_container_width=True)
