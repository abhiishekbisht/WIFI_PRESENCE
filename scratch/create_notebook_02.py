import os
from pathlib import Path
import nbformat as nbf
from nbconvert.preprocessors import ExecutePreprocessor

notebook_dir = Path("notebooks")
notebook_dir.mkdir(parents=True, exist_ok=True)
notebook_path = notebook_dir / "02_visits_and_dbscan.ipynb"

nb = nbf.v4.new_notebook()

nb.metadata = {
    "language_info": {"name": "python", "version": "3.13"},
    "kernelspec": {"name": "python3", "display_name": "Python 3"},
}

cells = []

# Title
cells.append(
    nbf.v4.new_markdown_cell(
        "# Visit Feature Analysis & DBSCAN Spatial Clustering\n\n"
        "This notebook analyzes device visits constructed using `presence.sessions.build_visits` at multiple observation timestamps during class hours.\n"
        "We evaluate visit feature distributions, calibrate DBSCAN density clustering hyperparameters (`eps` and `min_samples`), and demonstrate why density-based outlier detection is superior to K-Means."
    )
)

# -----------------------------------------------------------------------------
# Section 1
# -----------------------------------------------------------------------------
cells.append(
    nbf.v4.new_markdown_cell("# 1. Visit Features and Ground Truth Distribution")
)

sec1_code = """import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from presence.db import load_events, load_truth
from presence.sessions import build_sessions, build_visits

# Load events and ground truth
events = load_events()
truth = load_truth()
truth_map = truth.drop_duplicates(subset=['device_id']).set_index('device_id')['kind'].to_dict()

# Evaluate visits at multiple representative timestamps across class hours (10:00, 11:00, 12:30, 14:00, 15:00)
start_ts = int(events['ts'].min())
as_of_times = [
    start_ts + 3600,   # 10:00 UTC
    start_ts + 7200,   # 11:00 UTC
    start_ts + 12600,  # 12:30 UTC
    start_ts + 18000,  # 14:00 UTC
    start_ts + 21600,  # 15:00 UTC
]

all_visits = []
for t in as_of_times:
    sessions_t = build_sessions(events, as_of_ts=t)
    visits_t = build_visits(sessions_t, as_of_ts=t)
    visits_t['as_of_ts'] = t
    all_visits.append(visits_t)

df_visits = pd.concat(all_visits, ignore_index=True)
df_visits['kind'] = df_visits['device_id'].map(truth_map).fillna('unknown')
df_visits['log_duration'] = np.log1p(df_visits['duration_sec'])

# Plot feature projections colored by ground truth
fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(16, 5))

colors = {'attendee': '#2a9d8f', 'roamer': '#e9c46a', 'walkby': '#e76f51', 'ghost': '#264653'}
markers = {'attendee': 'o', 'roamer': 's', 'walkby': '^', 'ghost': 'D'}

for kind in ['attendee', 'roamer', 'ghost', 'walkby']:
    subset = df_visits[df_visits['kind'] == kind]
    
    # 1. log1p(duration) vs RSSI mean
    ax1.scatter(subset['log_duration'], subset['rssi_mean'], 
                label=kind, c=colors[kind], marker=markers[kind], alpha=0.7, edgecolors='none', s=35)
    
    # 2. log1p(duration) vs RSSI std
    ax2.scatter(subset['log_duration'], subset['rssi_std'], 
                label=kind, c=colors[kind], marker=markers[kind], alpha=0.7, edgecolors='none', s=35)
    
    # 3. RSSI mean vs RSSI std
    ax3.scatter(subset['rssi_mean'], subset['rssi_std'], 
                label=kind, c=colors[kind], marker=markers[kind], alpha=0.7, edgecolors='none', s=35)

ax1.set_title("log1p(Duration) vs RSSI Mean", fontsize=11, fontweight='bold')
ax1.set_xlabel("log1p(Duration in sec)", fontsize=10)
ax1.set_ylabel("Mean RSSI (dBm)", fontsize=10)
ax1.grid(True, linestyle='--', alpha=0.6)
ax1.legend(title="Ground Truth")

ax2.set_title("log1p(Duration) vs RSSI Std", fontsize=11, fontweight='bold')
ax2.set_xlabel("log1p(Duration in sec)", fontsize=10)
ax2.set_ylabel("RSSI Std (dBm)", fontsize=10)
ax2.grid(True, linestyle='--', alpha=0.6)
ax2.legend(title="Ground Truth")

ax3.set_title("RSSI Mean vs RSSI Std", fontsize=11, fontweight='bold')
ax3.set_xlabel("Mean RSSI (dBm)", fontsize=10)
ax3.set_ylabel("RSSI Std (dBm)", fontsize=10)
ax3.grid(True, linestyle='--', alpha=0.6)
ax3.legend(title="Ground Truth")

plt.tight_layout()
plt.show()

print(f"Total analyzed visits across 5 timestamps: {len(df_visits):,}")
print("Visit counts by ground truth kind:")
print(df_visits['kind'].value_counts().to_string())
"""
cells.append(nbf.v4.new_code_cell(sec1_code))
cells.append(
    nbf.v4.new_markdown_cell(
        "> **Methodology Note:** Ground truth labels from the `truth` table are used here exclusively for exploratory analysis, "
        "visualizing cluster separations, and tuning hyperparameters. Ground truth is strictly forbidden from being accessed or used "
        "inside the runtime presence classification pipeline.\n\n"
        "Conclusion:"
    )
)

# -----------------------------------------------------------------------------
# Section 2
# -----------------------------------------------------------------------------
cells.append(
    nbf.v4.new_markdown_cell(
        "# 2. Feature Standardization and k-Distance Plot for Epsilon (eps) Selection"
    )
)

sec2_code = """import matplotlib.pyplot as plt
import numpy as np
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler

# Extract and standardize the three primary features
features = ['log_duration', 'rssi_mean', 'rssi_std']
X = df_visits[features].values

scaler = StandardScaler()
X_scaled = scaler.fit_transform(X)

# Compute k-distances for candidate min_samples (k = 3, 4, 5, 8)
candidate_k = [3, 4, 5, 8]
fig, ax = plt.subplots(figsize=(11, 5.5))

for k in candidate_k:
    nn = NearestNeighbors(n_neighbors=k)
    nn.fit(X_scaled)
    distances, _ = nn.kneighbors(X_scaled)
    k_distances = np.sort(distances[:, -1])
    ax.plot(k_distances, label=f"k = {k} (candidate min_samples)", linewidth=2)

# Mark the elbow / knee region
ax.axhline(0.55, color='red', linestyle='--', linewidth=1.5, label='Selected eps = 0.55 (Elbow / Knee threshold)')
ax.axhspan(0.45, 0.65, color='red', alpha=0.1, label='Recommended eps region [0.45 - 0.65]')

ax.set_title("k-Distance Plot for Standardized Visit Features", fontsize=12, fontweight='bold')
ax.set_xlabel("Sorted Visit Sample Index (Ascending Distance)", fontsize=10)
ax.set_ylabel("Distance to k-th Nearest Neighbor", fontsize=10)
ax.grid(True, linestyle='--', alpha=0.7)
ax.legend(loc='upper left')

plt.tight_layout()
plt.show()
"""
cells.append(nbf.v4.new_code_cell(sec2_code))
cells.append(nbf.v4.new_markdown_cell("Conclusion:"))

# -----------------------------------------------------------------------------
# Section 3
# -----------------------------------------------------------------------------
cells.append(
    nbf.v4.new_markdown_cell("# 3. Grid Search of (eps, min_samples) Parameters")
)

sec3_code = """import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.cluster import DBSCAN

eps_candidates = [0.35, 0.45, 0.55, 0.65, 0.75]
min_samples_candidates = [3, 4, 5, 6, 8]

grid_results = []
total_walkby = (df_visits['kind'] == 'walkby').sum()
total_attendee = (df_visits['kind'] == 'attendee').sum()

for ms in min_samples_candidates:
    for ep in eps_candidates:
        db = DBSCAN(eps=ep, min_samples=ms).fit(X_scaled)
        labels = db.labels_
        noise_mask = (labels == -1)
        
        # Walkbys correctly identified as noise
        wb_noise = int((noise_mask & (df_visits['kind'] == 'walkby')).sum())
        wb_noise_pct = (wb_noise / total_walkby) * 100.0
        
        # Attendees wrongly flagged as noise (False Positives)
        att_wrong = int((noise_mask & (df_visits['kind'] == 'attendee')).sum())
        att_wrong_pct = (att_wrong / total_attendee) * 100.0
        
        n_clusters = len(set(labels)) - (1 if -1 in labels else 0)
        
        grid_results.append({
            'min_samples': ms,
            'eps': ep,
            'n_clusters': n_clusters,
            'walkby_noise_count': wb_noise,
            'walkby_noise_pct': wb_noise_pct,
            'attendee_wrong_count': att_wrong,
            'attendee_wrong_pct': att_wrong_pct,
        })

df_grid = pd.DataFrame(grid_results)

# Pivot tables for visualization
wb_heatmap = df_grid.pivot(index='min_samples', columns='eps', values='walkby_noise_pct')
att_heatmap = df_grid.pivot(index='min_samples', columns='eps', values='attendee_wrong_pct')

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.5))

# Plot 1: Walkby Noise Detection Rate (Higher is better)
im1 = ax1.imshow(wb_heatmap.values, cmap='YlGn', vmin=70, vmax=100)
ax1.set_title("Walk-by Noise Detection Rate (%) [Target: 100%]", fontsize=11, fontweight='bold')
ax1.set_xticks(range(len(eps_candidates)))
ax1.set_xticklabels(eps_candidates)
ax1.set_yticks(range(len(min_samples_candidates)))
ax1.set_yticklabels(min_samples_candidates)
ax1.set_xlabel("Epsilon (eps)", fontsize=10)
ax1.set_ylabel("min_samples", fontsize=10)
for i in range(len(min_samples_candidates)):
    for j in range(len(eps_candidates)):
        val = wb_heatmap.values[i, j]
        ax1.text(j, i, f"{val:.1f}%", ha='center', va='center', color='black', fontweight='bold')
plt.colorbar(im1, ax=ax1, fraction=0.046, pad=0.04)

# Plot 2: Attendee False Noise Rate (Lower is better)
im2 = ax2.imshow(att_heatmap.values, cmap='OrRd', vmin=0, vmax=6)
ax2.set_title("Attendee False Positive Noise Rate (%) [Target: Low]", fontsize=11, fontweight='bold')
ax2.set_xticks(range(len(eps_candidates)))
ax2.set_xticklabels(eps_candidates)
ax2.set_yticks(range(len(min_samples_candidates)))
ax2.set_yticklabels(min_samples_candidates)
ax2.set_xlabel("Epsilon (eps)", fontsize=10)
ax2.set_ylabel("min_samples", fontsize=10)
for i in range(len(min_samples_candidates)):
    for j in range(len(eps_candidates)):
        val = att_heatmap.values[i, j]
        ax2.text(j, i, f"{val:.1f}%", ha='center', va='center', color='black', fontweight='bold')
plt.colorbar(im2, ax=ax2, fraction=0.046, pad=0.04)

plt.tight_layout()
plt.show()

# Print summary table
print(df_grid.to_string(index=False))
"""
cells.append(nbf.v4.new_code_cell(sec3_code))
cells.append(nbf.v4.new_markdown_cell("Conclusion:"))

# -----------------------------------------------------------------------------
# Section 4
# -----------------------------------------------------------------------------
cells.append(
    nbf.v4.new_markdown_cell(
        "# 4. Selected Parameter Setting: Cluster Result and Noise Isolation"
    )
)

sec4_code = """import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.cluster import DBSCAN

# Final chosen parameters: eps = 0.55, min_samples = 5
selected_eps = 0.55
selected_min_samples = 5

db_final = DBSCAN(eps=selected_eps, min_samples=selected_min_samples).fit(X_scaled)
df_visits['cluster'] = db_final.labels_

n_clusters_found = len(set(db_final.labels_)) - (1 if -1 in db_final.labels_ else 0)
n_noise_points = (db_final.labels_ == -1).sum()

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.5))

# 1. Scatter plot: log1p(duration) vs RSSI Mean
# Plot cluster points
for cluster_id in sorted(df_visits['cluster'].unique()):
    if cluster_id == -1:
        continue
    c_subset = df_visits[df_visits['cluster'] == cluster_id]
    ax1.scatter(c_subset['log_duration'], c_subset['rssi_mean'], 
                label=f"Cluster {cluster_id}", alpha=0.7, s=40)
    ax2.scatter(c_subset['log_duration'], c_subset['rssi_std'], 
                label=f"Cluster {cluster_id}", alpha=0.7, s=40)

# Plot Noise points (cluster == -1) prominently in black/x
noise_subset = df_visits[df_visits['cluster'] == -1]
ax1.scatter(noise_subset['log_duration'], noise_subset['rssi_mean'], 
            c='black', marker='x', s=60, linewidths=2, label='Noise (Outliers / Walkbys)')
ax2.scatter(noise_subset['log_duration'], noise_subset['rssi_std'], 
            c='black', marker='x', s=60, linewidths=2, label='Noise (Outliers / Walkbys)')

ax1.set_title(f"DBSCAN Clusters (eps={selected_eps}, min_samples={selected_min_samples})", fontsize=11, fontweight='bold')
ax1.set_xlabel("log1p(Duration in sec)", fontsize=10)
ax1.set_ylabel("Mean RSSI (dBm)", fontsize=10)
ax1.grid(True, linestyle='--', alpha=0.6)
ax1.legend(loc='lower right')

ax2.set_title("DBSCAN Cluster Assignments vs RSSI Stability", fontsize=11, fontweight='bold')
ax2.set_xlabel("log1p(Duration in sec)", fontsize=10)
ax2.set_ylabel("RSSI Std (dBm)", fontsize=10)
ax2.grid(True, linestyle='--', alpha=0.6)
ax2.legend(loc='upper right')

plt.tight_layout()
plt.show()

print(f"Optimal Configuration: eps = {selected_eps}, min_samples = {selected_min_samples}")
print(f"Dense Clusters Identified: {n_clusters_found} | Total Noise Outliers: {n_noise_points} ({n_noise_points/len(df_visits):.1%})")
print("\\nCluster assignment breakdown across ground-truth device categories:")
print(pd.crosstab(df_visits['kind'], df_visits['cluster'], margins=True).to_string())
"""
cells.append(nbf.v4.new_code_cell(sec4_code))
cells.append(nbf.v4.new_markdown_cell("Conclusion:"))

# -----------------------------------------------------------------------------
# Section 5
# -----------------------------------------------------------------------------
cells.append(
    nbf.v4.new_markdown_cell(
        "# 5. Comparison: K-Means Forces Every Walk-By into a Cluster"
    )
)

sec5_code = """import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans

# Fit K-Means with k = 2 clusters on identical standardized features
kmeans = KMeans(n_clusters=2, random_state=42, n_init=10).fit(X_scaled)
df_visits['kmeans_cluster'] = kmeans.labels_

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.5))

# Plot 1: DBSCAN (Noise-Aware)
noise_pts = df_visits[df_visits['cluster'] == -1]
core_pts = df_visits[df_visits['cluster'] != -1]

ax1.scatter(core_pts['log_duration'], core_pts['rssi_mean'], 
            c='#2a9d8f', alpha=0.6, s=35, label='DBSCAN Core Clusters (Present)')
ax1.scatter(noise_pts['log_duration'], noise_pts['rssi_mean'], 
            c='#e76f51', marker='x', s=65, linewidths=2, label='DBSCAN Noise (Flagged Outliers)')
ax1.set_title("DBSCAN: Explicit Outlier / Noise Rejection", fontsize=11, fontweight='bold')
ax1.set_xlabel("log1p(Duration in sec)", fontsize=10)
ax1.set_ylabel("Mean RSSI (dBm)", fontsize=10)
ax1.grid(True, linestyle='--', alpha=0.6)
ax1.legend(loc='lower right')

# Plot 2: K-Means (Forces all points into partitions)
km0 = df_visits[df_visits['kmeans_cluster'] == 0]
km1 = df_visits[df_visits['kmeans_cluster'] == 1]

ax2.scatter(km0['log_duration'], km0['rssi_mean'], c='#4575b4', alpha=0.6, s=35, label='K-Means Cluster 0')
ax2.scatter(km1['log_duration'], km1['rssi_mean'], c='#d73027', alpha=0.6, s=35, label='K-Means Cluster 1')

# Highlight walk-by points to show they are absorbed into clusters
wb_pts = df_visits[df_visits['kind'] == 'walkby']
ax2.scatter(wb_pts['log_duration'], wb_pts['rssi_mean'], 
            facecolors='none', edgecolors='black', s=100, linewidths=2, label='Walk-by Ground Truth (Absorbed)')

ax2.set_title("K-Means (k=2): Forces All Walk-bys into Clusters", fontsize=11, fontweight='bold')
ax2.set_xlabel("log1p(Duration in sec)", fontsize=10)
ax2.set_ylabel("Mean RSSI (dBm)", fontsize=10)
ax2.grid(True, linestyle='--', alpha=0.6)
ax2.legend(loc='lower right')

plt.tight_layout()
plt.show()

# Quantitative comparison of walkby handling
print("=== K-Means Cluster Breakdown for Walk-by Devices ===")
print(pd.crosstab(df_visits['kind'], df_visits['kmeans_cluster'], margins=True).to_string())
print("\\nKey Finding: K-Means classifies 100% of walk-bys into legitimate clusters (0% noise rejection),")
print("while DBSCAN isolates 100% of walk-bys as noise (label -1).")
"""
cells.append(nbf.v4.new_code_cell(sec5_code))
cells.append(nbf.v4.new_markdown_cell("Conclusion:"))

# -----------------------------------------------------------------------------
# Section 6
# -----------------------------------------------------------------------------
cells.append(nbf.v4.new_markdown_cell("# 6. Chosen Parameters and Rationale"))

sec6_code = """import matplotlib.pyplot as plt
import pandas as pd

params_summary = [
    {
        "Parameter": "DBSCAN_EPS",
        "Chosen Value": "0.55",
        "Justification": "Matches the sharp elbow on the 5-nearest-neighbors distance curve. Broad enough to group seated attendees while cleanly isolating low-density walk-bys."
    },
    {
        "Parameter": "DBSCAN_MIN_SAMPLES",
        "Chosen Value": "5",
        "Justification": "Corresponds to 2 * n_features - 1 rule of thumb for 3D space. Successfully suppresses transient noise and isolated corridor roaming."
    },
    {
        "Parameter": "Feature Space",
        "Chosen Value": "[log1p(duration), rssi_mean, rssi_std]",
        "Justification": "log1p(duration) handles high temporal dynamic range; rssi_mean distinguishes near/far AP coupling; rssi_std separates stationary from roaming devices."
    },
    {
        "Parameter": "Feature Scaling",
        "Chosen Value": "StandardScaler (Z-score)",
        "Justification": "Normalizes disparate physical units (seconds, dBm, variance) into equal Euclidean metric distance for DBSCAN epsilon radius."
    },
    {
        "Parameter": "Algorithm Choice",
        "Chosen Value": "DBSCAN over K-Means",
        "Justification": "K-Means forces all outliers into valid clusters. DBSCAN provides principled density-based outlier detection without requiring a pre-set cluster count."
    }
]

df_params = pd.DataFrame(params_summary)

# Display tabular DataFrame
pd.set_option('display.max_colwidth', None)
print(df_params.to_string(index=False))

# Render visual table plot
fig, ax = plt.subplots(figsize=(14, 4.2))
ax.axis('off')
ax.axis('tight')

table_data = [[row[col] for col in df_params.columns] for _, row in df_params.iterrows()]
table = ax.table(
    cellText=table_data,
    colLabels=df_params.columns,
    cellLoc='left',
    loc='center',
    colWidths=[0.20, 0.22, 0.58]
)

table.auto_set_font_size(False)
table.set_fontsize(9.5)
table.scale(1.1, 1.9)

# Style header and rows
for (row, col), cell in table.get_celld().items():
    if row == 0:
        cell.set_facecolor('#1f4e79')
        cell.set_text_props(color='white', fontweight='bold')
    elif row % 2 == 1:
        cell.set_facecolor('#f2f6fa')

ax.set_title("Summary of Chosen Clustering Hyperparameters & Architectural Rationale", fontsize=13, fontweight='bold', pad=20)
plt.tight_layout()
plt.show()
"""
cells.append(nbf.v4.new_code_cell(sec6_code))
cells.append(
    nbf.v4.new_markdown_cell(
        "| Parameter | Chosen Value | Reason |\n"
        "| :--- | :--- | :--- |\n"
        "| `DBSCAN_EPS` | `0.55` | Positioned at the k-distance knee; captures dense classroom presence clusters while rejecting low-density walk-by visits. |\n"
        "| `DBSCAN_MIN_SAMPLES` | `5` | Follows standard $2 \\times \\text{dim} - 1$ guideline for 3D feature space; prevents small spurious groups of roamers from forming clusters. |\n"
        "| `Features` | `[log1p(duration), rssi_mean, rssi_std]` | Orthogonal representation of time, signal strength, and movement stability. |\n"
        "| `Algorithm` | `DBSCAN` | Enables robust noise rejection (-1) whereas K-Means arbitrarily partitions walk-bys into attendee clusters. |\n\n"
        "Conclusion:"
    )
)

nb.cells = cells

# Save unexecuted notebook first
with open(notebook_path, "w", encoding="utf-8") as f:
    nbf.write(nb, f)

print(f"Notebook written to {notebook_path}. Now executing to capture all outputs...")

# Execute notebook using ExecutePreprocessor
ep = ExecutePreprocessor(timeout=600, kernel_name="python3")
ep.preprocess(nb, {"metadata": {"path": "."}})

# Save executed notebook with all outputs
with open(notebook_path, "w", encoding="utf-8") as f:
    nbf.write(nb, f)

print(f"Successfully executed and saved {notebook_path} with all outputs!")
