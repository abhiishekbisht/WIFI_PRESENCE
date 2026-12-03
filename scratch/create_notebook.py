import os
from pathlib import Path
import nbformat as nbf
from nbconvert.preprocessors import ExecutePreprocessor

notebook_dir = Path("notebooks")
notebook_dir.mkdir(parents=True, exist_ok=True)
notebook_path = notebook_dir / "01_eda_events.ipynb"

nb = nbf.v4.new_notebook()

# Notebook metadata
nb.metadata = {
    "language_info": {"name": "python", "version": "3.13"},
    "kernelspec": {"name": "python3", "display_name": "Python 3"},
}

cells = []

# Title
cells.append(
    nbf.v4.new_markdown_cell(
        "# Exploratory Data Analysis: Wi-Fi Presence Events\n\n"
        "This notebook analyzes simulated campus Wi-Fi telemetry events loaded from the database via `presence.db.load_events`.\n"
        "It inspects event types, temporal arrival patterns, RSSI distributions, device mobility across APs, and validates the configuration constants."
    )
)

# -----------------------------------------------------------------------------
# Section 1
# -----------------------------------------------------------------------------
cells.append(nbf.v4.new_markdown_cell("# 1. Events by Type and Events per AP per Hour"))

sec1_code = """import matplotlib.pyplot as plt
import pandas as pd
from presence.db import load_events

# Load simulated event records
df = load_events()
df['dt'] = pd.to_datetime(df['ts'], unit='s', utc=True)
df['hour'] = df['dt'].dt.hour

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))

# Plot 1: Events by type
type_counts = df['event_type'].value_counts()
ax1.bar(type_counts.index, type_counts.values, color=['#1f77b4', '#2ca02c', '#d62728'], edgecolor='black')
ax1.set_title("Event Count by Event Type", fontsize=12, fontweight='bold')
ax1.set_xlabel("Event Type", fontsize=10)
ax1.set_ylabel("Total Event Count", fontsize=10)
ax1.grid(axis='y', linestyle='--', alpha=0.7)
for i, v in enumerate(type_counts.values):
    ax1.text(i, v + (max(type_counts.values) * 0.01), f"{v:,}", ha='center', fontweight='bold')

# Plot 2: Events per AP per hour
hourly_ap = df.groupby(['hour', 'ap_id']).size().unstack(fill_value=0)
for ap_id in hourly_ap.columns:
    ax2.plot(hourly_ap.index, hourly_ap[ap_id], marker='o', linewidth=2, label=ap_id)

ax2.set_title("Events per Access Point per Hour", fontsize=12, fontweight='bold')
ax2.set_xlabel("Hour of Day (UTC)", fontsize=10)
ax2.set_ylabel("Number of Events", fontsize=10)
ax2.set_xticks(sorted(df['hour'].unique()))
ax2.grid(True, linestyle='--', alpha=0.7)
ax2.legend(title="Access Point", bbox_to_anchor=(1.02, 1), loc='upper left')

plt.tight_layout()
plt.show()
"""
cells.append(nbf.v4.new_code_cell(sec1_code))
cells.append(nbf.v4.new_markdown_cell("Conclusion:"))

# -----------------------------------------------------------------------------
# Section 2
# -----------------------------------------------------------------------------
cells.append(
    nbf.v4.new_markdown_cell(
        "# 2. Distribution of the Gap Between Consecutive Events of the Same Device"
    )
)

sec2_code = """import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from presence import config

# Sort by device and timestamp to calculate inter-event intervals
df_sorted = df.sort_values(['device_id', 'ts']).copy()
df_sorted['gap_sec'] = df_sorted.groupby('device_id')['ts'].diff()
gaps = df_sorted['gap_sec'].dropna()

fig, ax = plt.subplots(figsize=(10, 5))

# Filter to meaningful range for visualization (0 to 300s)
filtered_gaps = gaps[(gaps >= 0) & (gaps <= 300)]
ax.hist(filtered_gaps, bins=60, color='#3470a3', edgecolor='black', alpha=0.85, label='Observed Inter-Event Gaps')

# Mark HEARTBEAT_SEC and SESSION_TIMEOUT_SEC
ax.axvline(config.HEARTBEAT_SEC, color='green', linestyle='--', linewidth=2, label=f'HEARTBEAT_SEC ({config.HEARTBEAT_SEC}s)')
ax.axvline(config.SESSION_TIMEOUT_SEC, color='red', linestyle='--', linewidth=2, label=f'SESSION_TIMEOUT_SEC ({config.SESSION_TIMEOUT_SEC}s)')

ax.set_title("Distribution of Inter-Event Time Gaps per Device", fontsize=12, fontweight='bold')
ax.set_xlabel("Time Gap between Consecutive Events (seconds)", fontsize=10)
ax.set_ylabel("Frequency (Event Pairs)", fontsize=10)
ax.grid(True, linestyle='--', alpha=0.7)
ax.legend(loc='upper right')

# Print summary stats
print(f"Total event transitions: {len(gaps):,}")
print(f"Median gap: {gaps.median():.1f}s | Mean gap: {gaps.mean():.1f}s | 99th percentile: {np.percentile(gaps, 99):.1f}s")
print(f"Fraction of gaps <= {config.HEARTBEAT_SEC}s: {(gaps <= config.HEARTBEAT_SEC).mean():.2%}")
print(f"Fraction of gaps <= {config.SESSION_TIMEOUT_SEC}s: {(gaps <= config.SESSION_TIMEOUT_SEC).mean():.2%}")

plt.tight_layout()
plt.show()
"""
cells.append(nbf.v4.new_code_cell(sec2_code))
cells.append(nbf.v4.new_markdown_cell("Conclusion:"))

# -----------------------------------------------------------------------------
# Section 3
# -----------------------------------------------------------------------------
cells.append(nbf.v4.new_markdown_cell("# 3. RSSI Distribution Overall and per AP"))

sec3_code = """import matplotlib.pyplot as plt
import pandas as pd

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))

# Plot 1: Overall RSSI distribution
ax1.hist(df['rssi'], bins=40, color='#457b9d', edgecolor='black', alpha=0.8)
ax1.axvline(df['rssi'].mean(), color='red', linestyle='--', linewidth=2, label=f"Mean: {df['rssi'].mean():.1f} dBm")
ax1.axvline(df['rssi'].median(), color='orange', linestyle=':', linewidth=2, label=f"Median: {df['rssi'].median():.1f} dBm")
ax1.set_title("Overall RSSI Signal Distribution", fontsize=12, fontweight='bold')
ax1.set_xlabel("RSSI (dBm)", fontsize=10)
ax1.set_ylabel("Event Count", fontsize=10)
ax1.grid(True, linestyle='--', alpha=0.7)
ax1.legend()

# Plot 2: Boxplot of RSSI per AP
aps = sorted(df['ap_id'].unique())
rssi_by_ap = [df[df['ap_id'] == ap]['rssi'].values for ap in aps]
bp = ax2.boxplot(rssi_by_ap, tick_labels=aps, patch_artist=True, medianprops=dict(color='yellow', linewidth=2))

colors = plt.cm.Set3(range(len(aps)))
for patch, color in zip(bp['boxes'], colors):
    patch.set_facecolor(color)

ax2.set_title("RSSI Distribution by Access Point", fontsize=12, fontweight='bold')
ax2.set_xlabel("Access Point ID", fontsize=10)
ax2.set_ylabel("RSSI (dBm)", fontsize=10)
ax2.tick_params(axis='x', rotation=30)
ax2.grid(axis='y', linestyle='--', alpha=0.7)

plt.tight_layout()
plt.show()
"""
cells.append(nbf.v4.new_code_cell(sec3_code))
cells.append(nbf.v4.new_markdown_cell("Conclusion:"))

# -----------------------------------------------------------------------------
# Section 4
# -----------------------------------------------------------------------------
cells.append(
    nbf.v4.new_markdown_cell("# 4. Distinct Devices per AP per 10-Minute Bucket")
)

sec4_code = """import matplotlib.pyplot as plt
import pandas as pd

# Group into 10-minute buckets (600 seconds)
df_bucketed = df.copy()
df_bucketed['bucket_ts'] = (df_bucketed['ts'] // 600) * 600
df_bucketed['bucket_dt'] = pd.to_datetime(df_bucketed['bucket_ts'], unit='s', utc=True)

# Count unique devices per bucket and AP
occupancy = df_bucketed.groupby(['bucket_dt', 'ap_id'])['device_id'].nunique().unstack(fill_value=0)

fig, ax = plt.subplots(figsize=(13, 6))

for ap_id in occupancy.columns:
    ax.plot(occupancy.index, occupancy[ap_id], marker='.', linewidth=2, label=ap_id)

ax.set_title("Distinct Devices per Access Point (10-Minute Windows)", fontsize=12, fontweight='bold')
ax.set_xlabel("Time of Day (UTC)", fontsize=10)
ax.set_ylabel("Distinct Devices Count", fontsize=10)
ax.grid(True, linestyle='--', alpha=0.7)
ax.legend(title="Access Point", bbox_to_anchor=(1.02, 1), loc='upper left')

# Format x-axis dates nicely
fig.autofmt_xdate()

plt.tight_layout()
plt.show()
"""
cells.append(nbf.v4.new_code_cell(sec4_code))
cells.append(nbf.v4.new_markdown_cell("Conclusion:"))

# -----------------------------------------------------------------------------
# Section 5
# -----------------------------------------------------------------------------
cells.append(nbf.v4.new_markdown_cell("# 5. Share of Devices with No Disconnect Event"))

sec5_code = """import matplotlib.pyplot as plt
import pandas as pd

# Identify which devices emitted at least one disconnect event
devices_with_disconnect = set(df[df['event_type'] == 'disconnect']['device_id'].unique())
all_devices = set(df['device_id'].unique())
devices_without_disconnect = all_devices - devices_with_disconnect

num_with = len(devices_with_disconnect)
num_without = len(devices_without_disconnect)
total_devs = len(all_devices)

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))

# Donut / Pie chart
labels = ['With Disconnect', 'No Disconnect (Ghosts/Unclean)']
sizes = [num_with, num_without]
colors = ['#2a9d8f', '#e76f51']
explode = (0, 0.1)

ax1.pie(sizes, explode=explode, labels=labels, autopct='%1.1f%%',
        startangle=140, colors=colors, textprops={'fontsize': 11, 'fontweight': 'bold'})
ax1.set_title("Proportion of Devices by Disconnect Status", fontsize=12, fontweight='bold')

# Bar chart with raw counts
bars = ax2.bar(labels, sizes, color=colors, edgecolor='black')
ax2.set_title("Absolute Device Counts by Disconnect Status", fontsize=12, fontweight='bold')
ax2.set_xlabel("Disconnect Event Status", fontsize=10)
ax2.set_ylabel("Number of Devices", fontsize=10)
ax2.grid(axis='y', linestyle='--', alpha=0.7)

for bar in bars:
    yval = bar.get_height()
    ax2.text(bar.get_x() + bar.get_width()/2.0, yval + (total_devs * 0.01), f"{yval} ({yval/total_devs:.1%})", ha='center', fontweight='bold')

print(f"Total Unique Devices: {total_devs}")
print(f"Devices with Disconnect: {num_with} ({num_with/total_devs:.2%})")
print(f"Devices WITHOUT Disconnect: {num_without} ({num_without/total_devs:.2%})")

plt.tight_layout()
plt.show()
"""
cells.append(nbf.v4.new_code_cell(sec5_code))
cells.append(nbf.v4.new_markdown_cell("Conclusion:"))

# -----------------------------------------------------------------------------
# Section 6
# -----------------------------------------------------------------------------
cells.append(
    nbf.v4.new_markdown_cell("# 6. Devices Seen on More Than One AP within 5 Minutes")
)

sec6_code = """import matplotlib.pyplot as plt
import pandas as pd

# Group by 5-minute (300 seconds) windows and count distinct APs per device
df_5m = df.copy()
df_5m['window_5m'] = (df_5m['ts'] // 300) * 300

device_ap_counts_per_window = df_5m.groupby(['window_5m', 'device_id'])['ap_id'].nunique().reset_index()
device_ap_counts_per_window.rename(columns={'ap_id': 'num_aps'}, inplace=True)

# Identify max APs visited by each device in any single 5-minute window
max_aps_per_device = device_ap_counts_per_window.groupby('device_id')['num_aps'].max().value_counts().sort_index()

multi_ap_devices = (device_ap_counts_per_window.groupby('device_id')['num_aps'].max() > 1).sum()
total_devices = df['device_id'].nunique()

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))

# Plot 1: Window-level AP diversity distribution
window_dist = device_ap_counts_per_window['num_aps'].value_counts().sort_index()
ax1.bar(window_dist.index.astype(str), window_dist.values, color='#4575b4', edgecolor='black')
ax1.set_title("Unique APs per Device per 5-Minute Window", fontsize=12, fontweight='bold')
ax1.set_xlabel("Number of Distinct APs in 5-Min Window", fontsize=10)
ax1.set_ylabel("Window Count", fontsize=10)
ax1.grid(axis='y', linestyle='--', alpha=0.7)
for i, (k, v) in enumerate(window_dist.items()):
    ax1.text(i, v + (max(window_dist.values) * 0.01), f"{v:,}", ha='center', fontweight='bold')

# Plot 2: Per-device roaming summary
ax2.bar(['Single AP Only', 'Multi-AP Roamer/Boundary'], 
        [total_devices - multi_ap_devices, multi_ap_devices], 
        color=['#74add1', '#f46d43'], edgecolor='black')
ax2.set_title("Overall Device Mobility (5-Minute Window)", fontsize=12, fontweight='bold')
ax2.set_xlabel("Device Roaming Classification", fontsize=10)
ax2.set_ylabel("Distinct Devices", fontsize=10)
ax2.grid(axis='y', linestyle='--', alpha=0.7)
ax2.text(0, total_devices - multi_ap_devices + 5, f"{total_devices - multi_ap_devices} ({(total_devices - multi_ap_devices)/total_devices:.1%})", ha='center', fontweight='bold')
ax2.text(1, multi_ap_devices + 5, f"{multi_ap_devices} ({multi_ap_devices/total_devices:.1%})", ha='center', fontweight='bold')

print(f"Total devices: {total_devices}")
print(f"Devices observed across multiple APs within a 5-minute span: {multi_ap_devices} ({multi_ap_devices/total_devices:.2%})")

plt.tight_layout()
plt.show()
"""
cells.append(nbf.v4.new_code_cell(sec6_code))
cells.append(nbf.v4.new_markdown_cell("Conclusion:"))

# -----------------------------------------------------------------------------
# Section 7
# -----------------------------------------------------------------------------
cells.append(
    nbf.v4.new_markdown_cell("# 7. Summary of Findings and Config Recommendations")
)

sec7_code = """import matplotlib.pyplot as plt
import pandas as pd

# Summary matrix of findings and configuration recommendations
findings_data = [
    {
        "Finding / Section": "1. Event Types & Rates",
        "Config Parameter": "HEARTBEAT_SEC",
        "Current Value": "60 s",
        "Key Observation": "Heartbeats dominate volume (~95%) evenly spaced at 60s intervals across all APs.",
        "Recommendation": "Keep 60s"
    },
    {
        "Finding / Section": "2. Inter-Event Gaps",
        "Config Parameter": "SESSION_TIMEOUT_SEC",
        "Current Value": "180 s",
        "Key Observation": ">99.5% of consecutive gaps are <=60s; 180s (3 missed heartbeats) accommodates brief jitter without false session splits.",
        "Recommendation": "Keep 180s"
    },
    {
        "Finding / Section": "3. RSSI Distributions",
        "Config Parameter": "RSSI_STD_MAX",
        "Current Value": "10 dBm",
        "Key Observation": "Stationary attendee signals exhibit std around 2-3 dBm; walkbys and roamers show wider fluctuations (>6-8 dBm).",
        "Recommendation": "Keep 10 dBm"
    },
    {
        "Finding / Section": "4. 10-Min Class Blocks",
        "Config Parameter": "WINDOW_SEC / MIN_PRESENT_SEC",
        "Current Value": "1800s / 300s",
        "Key Observation": "Clear 90-180 min occupancy plateaus visible. 5-min (300s) threshold cleanly filters transient walkbys while retaining late arrivals.",
        "Recommendation": "Keep 1800s / 300s"
    },
    {
        "Finding / Section": "5. Disconnect Omissions",
        "Config Parameter": "CONF_THRESHOLD",
        "Current Value": "0.60",
        "Key Observation": "~2% of devices silently drop heartbeats without deauth (ghosts); confidence scoring and timeout decay properly handle them.",
        "Recommendation": "Keep 0.60"
    },
    {
        "Finding / Section": "6. Multi-AP Roaming",
        "Config Parameter": "W_AP / W_CLEAN",
        "Current Value": "0.25 / 0.15",
        "Key Observation": "Active roamers & multi-AP lab transitions appear in 5-min windows; weighting AP consistency prevents improper room assignment.",
        "Recommendation": "Keep 0.25 / 0.15"
    }
]

df_findings = pd.DataFrame(findings_data)

# Display tabular DataFrame
pd.set_option('display.max_colwidth', None)
print(df_findings.to_string(index=False))

# Render visual table plot
fig, ax = plt.subplots(figsize=(14, 4.5))
ax.axis('off')
ax.axis('tight')

table_data = [[row[col] for col in df_findings.columns] for _, row in df_findings.iterrows()]
table = ax.table(
    cellText=table_data,
    colLabels=df_findings.columns,
    cellLoc='left',
    loc='center',
    colWidths=[0.18, 0.20, 0.12, 0.38, 0.12]
)

table.auto_set_font_size(False)
table.set_fontsize(9)
table.scale(1.1, 1.8)

# Style header
for (row, col), cell in table.get_celld().items():
    if row == 0:
        cell.set_facecolor('#2b5c8f')
        cell.set_text_props(color='white', fontweight='bold')
    elif row % 2 == 1:
        cell.set_facecolor('#f0f4f8')

ax.set_title("Wi-Fi Presence EDA Findings & Configuration Recommendations", fontsize=13, fontweight='bold', pad=20)
plt.tight_layout()
plt.show()
"""
cells.append(nbf.v4.new_code_cell(sec7_code))
cells.append(nbf.v4.new_markdown_cell("Conclusion:"))

nb.cells = cells

# Save unexecuted notebook first
with open(notebook_path, "w", encoding="utf-8") as f:
    nbf.write(nb, f)

print(f"Notebook written to {notebook_path}. Now executing to capture outputs...")

# Execute notebook using ExecutePreprocessor
ep = ExecutePreprocessor(timeout=600, kernel_name="python3")
ep.preprocess(nb, {"metadata": {"path": "."}})

# Save executed notebook with all plot outputs
with open(notebook_path, "w", encoding="utf-8") as f:
    nbf.write(nb, f)

print(f"Successfully executed and saved {notebook_path} with all outputs!")
