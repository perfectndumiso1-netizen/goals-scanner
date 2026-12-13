package com.playreport.app

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat

/** Notification channels: new analysis, goals in tracked matches, app updates. */
object Notifier {
    // Every channel has Punter’s Paradise's own sound (res/raw/pr_*.wav). Android fixes a channel's sound when the
    // channel is first created, so the ids carry a version suffix and the old channels are deleted.
    // v4 (2026-10-13): the whole family was re-synthesised — softer, warmer chimes that match what each
    // notification means (goal = rising arpeggio, pick = warm marimba, full-time = calm resolve, ...).
    const val CH_REPORTS = "reports_v4"
    const val CH_GOALS = "goals_v4"
    // v2: the update channel becomes HIGH importance with Punter’s Paradise's sound — a new release must
    // announce itself like goals do (the old silent, low-priority channel is deleted).
    const val CH_UPDATES = "updates_v2"
    const val CH_BETS = "bets_v4"
    const val CH_MATCH = "match_v4"
    const val CH_KICKOFF = "kickoff_v4"
    const val CH_TENNIS = "tennis_v4"
    const val CH_TICKETS = "tickets_v4"
    const val PREFS = "playreport"
    private val OLD_CHANNELS = listOf("reports", "goals", "bets", "match", "updates", "kickoff", "tennis", "tickets", "reports_v2", "goals_v2", "bets_v2", "match_v2", "kickoff_v2", "reports_v3", "goals_v3", "bets_v3", "match_v3", "kickoff_v3", "tennis_v3", "tickets_v3")

    private fun sound(ctx: Context, name: String): Uri =
        Uri.parse("android.resource://${ctx.packageName}/raw/$name")

    private val soundAttrs: AudioAttributes = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_NOTIFICATION_EVENT)
        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
        .build()

    private fun channel(ctx: Context, id: String, name: String, importance: Int, desc: String, soundName: String?,
                        vibrate: Boolean = true): NotificationChannel =
        NotificationChannel(id, name, importance).apply {
            description = desc
            if (soundName != null) setSound(sound(ctx, soundName), soundAttrs)
            enableVibration(vibrate)
            if (vibrate) vibrationPattern = longArrayOf(0, 180, 90, 180)
        }

    fun createChannels(ctx: Context) {
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        for (old in OLD_CHANNELS) try { nm.deleteNotificationChannel(old) } catch (e: Exception) { /* not present */ }
        nm.createNotificationChannel(channel(ctx, CH_REPORTS, "New analysis", NotificationManager.IMPORTANCE_DEFAULT,
            "A new Punter’s Paradise analysis has been published", "pr_report", vibrate = false))
        nm.createNotificationChannel(channel(ctx, CH_GOALS, "Goals in tracked matches", NotificationManager.IMPORTANCE_HIGH,
            "Score changes in tracked and shortlisted matches", "pr_goal"))
        nm.createNotificationChannel(channel(ctx, CH_BETS, "New selections & tickets", NotificationManager.IMPORTANCE_HIGH,
            "A new high-probability selection was found; one of your tickets was settled", "pr_selection"))
        nm.createNotificationChannel(channel(ctx, CH_KICKOFF, "Kick-off reminders", NotificationManager.IMPORTANCE_DEFAULT,
            "A tracked or favourite match is about to start", "pr_kickoff"))
        nm.createNotificationChannel(channel(ctx, CH_MATCH, "Half-time & full-time", NotificationManager.IMPORTANCE_DEFAULT,
            "Half-time and full-time scores of tracked matches", "pr_fulltime", vibrate = false))
        nm.createNotificationChannel(channel(ctx, CH_TENNIS, "Tennis live & results", NotificationManager.IMPORTANCE_HIGH,
            "Finished matches and kick-offs of your tennis favourites", "pr_tennis"))
        nm.createNotificationChannel(channel(ctx, CH_TICKETS, "Ticket results", NotificationManager.IMPORTANCE_HIGH,
            "One of your locked tickets was settled — won or lost", "pr_tickets"))
        nm.createNotificationChannel(channel(ctx, CH_UPDATES, "App updates", NotificationManager.IMPORTANCE_HIGH,
            "A newer version is available — tap to download it, then tap Install", "pr_report"))
    }

    /** Sound file (res/raw name) behind each channel — used by the Settings page previews. */
    fun soundFor(channel: String): String? = when (channel) {
        CH_REPORTS -> "pr_report"; CH_GOALS -> "pr_goal"; CH_BETS -> "pr_selection"; CH_KICKOFF -> "pr_kickoff"
        CH_MATCH -> "pr_fulltime"; CH_TENNIS -> "pr_tennis"; CH_TICKETS -> "pr_tickets"; CH_UPDATES -> "pr_report"
        else -> null
    }

    fun canNotify(ctx: Context): Boolean =
        Build.VERSION.SDK_INT < 33 ||
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    fun notify(ctx: Context, channel: String, id: Int, title: String, text: String, tab: String = "today") {
        if (!canNotify(ctx)) return
        try {
            val open = Intent(ctx, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
                putExtra("tab", tab)
            }
            val pi = PendingIntent.getActivity(ctx, id, open, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            val n = NotificationCompat.Builder(ctx, channel)
                .setSmallIcon(R.drawable.ic_stat_brand)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(NotificationCompat.BigTextStyle().bigText(text))
                .setContentIntent(pi)
                .setAutoCancel(true)
                .setPriority(if (channel == CH_GOALS || channel == CH_BETS || channel == CH_UPDATES) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
                .build()
            NotificationManagerCompat.from(ctx).notify(id, n)
        } catch (_: SecurityException) {
        } catch (_: Exception) {
        }
    }

    /**
     * Announce a newer release at most once per version, from any entry point (open app or background
     * worker). The content intent carries tab="install": tapping it downloads the verified APK and hands it
     * to the SYSTEM installer, which is where the user confirms — the app never installs by itself.
     */
    fun notifyUpdateOnce(ctx: Context, version: String, notes: String) {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        if (p.getString("update_notified", null) == version) return
        p.edit().putString("update_notified", version).apply()
        val whatsNew = notes.lines().map { it.trim().trimStart('-', '*', '•', ' ') }
            .filter { it.isNotBlank() && !it.startsWith("#") && !it.startsWith("Download") }.take(3)
        val text = if (whatsNew.isEmpty()) "Tap to download it — tickets and favourites are kept."
        else "New: " + whatsNew.joinToString(" · ") + " — tap to download it."
        notify(ctx, CH_UPDATES, 1002, "Punter’s Paradise $version is available", text, "install")
    }

    /** Remember a (match, score) pair so the same goal is never announced twice (app open or background). */
    fun goalSeen(ctx: Context, eid: String, score: String): Boolean {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val key = "score_$eid"
        val prev = p.getString(key, null)
        if (prev == score) return true
        p.edit().putString(key, score).apply()
        return false
    }
}
