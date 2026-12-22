import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:intl/intl.dart' as intl;

import 'events_localizations_en.dart';
import 'events_localizations_kk.dart';
import 'events_localizations_ru.dart';

// ignore_for_file: type=lint

/// Callers can lookup localized strings with an instance of EventsLocalizations
/// returned by `EventsLocalizations.of(context)`.
///
/// Applications need to include `EventsLocalizations.delegate()` in their app's
/// `localizationDelegates` list, and the locales they support in the app's
/// `supportedLocales` list. For example:
///
/// ```dart
/// import 'generated/events_localizations.dart';
///
/// return MaterialApp(
///   localizationsDelegates: EventsLocalizations.localizationsDelegates,
///   supportedLocales: EventsLocalizations.supportedLocales,
///   home: MyApplicationHome(),
/// );
/// ```
///
/// ## Update pubspec.yaml
///
/// Please make sure to update your pubspec.yaml to include the following
/// packages:
///
/// ```yaml
/// dependencies:
///   # Internationalization support.
///   flutter_localizations:
///     sdk: flutter
///   intl: any # Use the pinned version from flutter_localizations
///
///   # Rest of dependencies
/// ```
///
/// ## iOS Applications
///
/// iOS applications define key application metadata, including supported
/// locales, in an Info.plist file that is built into the application bundle.
/// To configure the locales supported by your app, you’ll need to edit this
/// file.
///
/// First, open your project’s ios/Runner.xcworkspace Xcode workspace file.
/// Then, in the Project Navigator, open the Info.plist file under the Runner
/// project’s Runner folder.
///
/// Next, select the Information Property List item, select Add Item from the
/// Editor menu, then select Localizations from the pop-up menu.
///
/// Select and expand the newly-created Localizations item then, for each
/// locale your application supports, add a new item and select the locale
/// you wish to add from the pop-up menu in the Value field. This list should
/// be consistent with the languages listed in the EventsLocalizations.supportedLocales
/// property.
abstract class EventsLocalizations {
  EventsLocalizations(String locale)
    : localeName = intl.Intl.canonicalizedLocale(locale.toString());

  final String localeName;

  static EventsLocalizations of(BuildContext context) {
    return Localizations.of<EventsLocalizations>(context, EventsLocalizations)!;
  }

  static const LocalizationsDelegate<EventsLocalizations> delegate =
      _EventsLocalizationsDelegate();

  /// A list of this localizations delegate along with the default localizations
  /// delegates.
  ///
  /// Returns a list of localizations delegates containing this delegate along with
  /// GlobalMaterialLocalizations.delegate, GlobalCupertinoLocalizations.delegate,
  /// and GlobalWidgetsLocalizations.delegate.
  ///
  /// Additional delegates can be added by appending to this list in
  /// MaterialApp. This list does not have to be used at all if a custom list
  /// of delegates is preferred or required.
  static const List<LocalizationsDelegate<dynamic>> localizationsDelegates =
      <LocalizationsDelegate<dynamic>>[
        delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
      ];

  /// A list of this localizations delegate's supported locales.
  static const List<Locale> supportedLocales = <Locale>[
    Locale('en'),
    Locale('kk'),
    Locale('ru'),
  ];

  /// No description provided for @loading.
  ///
  /// In en, this message translates to:
  /// **'Loading'**
  String get loading;

  /// No description provided for @clearSearch.
  ///
  /// In en, this message translates to:
  /// **'Clear search'**
  String get clearSearch;

  /// No description provided for @replace.
  ///
  /// In en, this message translates to:
  /// **'Replace'**
  String get replace;

  /// No description provided for @remove.
  ///
  /// In en, this message translates to:
  /// **'Remove'**
  String get remove;

  /// No description provided for @uploading.
  ///
  /// In en, this message translates to:
  /// **'Uploading'**
  String get uploading;

  /// No description provided for @gallery.
  ///
  /// In en, this message translates to:
  /// **'Gallery'**
  String get gallery;

  /// No description provided for @camera.
  ///
  /// In en, this message translates to:
  /// **'Camera'**
  String get camera;

  /// No description provided for @coverPickFailed.
  ///
  /// In en, this message translates to:
  /// **'Could not open the image. Please try again.'**
  String get coverPickFailed;

  /// No description provided for @coverUnsupported.
  ///
  /// In en, this message translates to:
  /// **'Unsupported image. Use JPEG, PNG or WebP.'**
  String get coverUnsupported;

  /// No description provided for @coverUploadFailed.
  ///
  /// In en, this message translates to:
  /// **'Cover upload failed. Please retry.'**
  String get coverUploadFailed;

  /// No description provided for @events.
  ///
  /// In en, this message translates to:
  /// **'Events'**
  String get events;

  /// No description provided for @title.
  ///
  /// In en, this message translates to:
  /// **'Title'**
  String get title;

  /// No description provided for @pending.
  ///
  /// In en, this message translates to:
  /// **'Pending'**
  String get pending;

  /// No description provided for @retry.
  ///
  /// In en, this message translates to:
  /// **'Retry'**
  String get retry;

  /// No description provided for @description.
  ///
  /// In en, this message translates to:
  /// **'Description'**
  String get description;

  /// No description provided for @itEquipment.
  ///
  /// In en, this message translates to:
  /// **'IT equipment'**
  String get itEquipment;

  /// No description provided for @materials.
  ///
  /// In en, this message translates to:
  /// **'Materials'**
  String get materials;

  /// No description provided for @done.
  ///
  /// In en, this message translates to:
  /// **'Done'**
  String get done;

  /// No description provided for @discard.
  ///
  /// In en, this message translates to:
  /// **'Discard'**
  String get discard;

  /// No description provided for @restore.
  ///
  /// In en, this message translates to:
  /// **'Restore'**
  String get restore;

  /// No description provided for @coordinatorComment.
  ///
  /// In en, this message translates to:
  /// **'Coordinator comment'**
  String get coordinatorComment;

  /// No description provided for @somethingWentWrong.
  ///
  /// In en, this message translates to:
  /// **'Something went wrong'**
  String get somethingWentWrong;

  /// No description provided for @networkUnavailable.
  ///
  /// In en, this message translates to:
  /// **'No connection. Check your network and try again.'**
  String get networkUnavailable;

  /// No description provided for @newEvent.
  ///
  /// In en, this message translates to:
  /// **'New event'**
  String get newEvent;

  /// No description provided for @editEvent.
  ///
  /// In en, this message translates to:
  /// **'Edit event'**
  String get editEvent;

  /// No description provided for @category.
  ///
  /// In en, this message translates to:
  /// **'Category'**
  String get category;

  /// No description provided for @date.
  ///
  /// In en, this message translates to:
  /// **'Date'**
  String get date;

  /// No description provided for @time.
  ///
  /// In en, this message translates to:
  /// **'Start time'**
  String get time;

  /// No description provided for @place.
  ///
  /// In en, this message translates to:
  /// **'Place'**
  String get place;

  /// No description provided for @registrationUrl.
  ///
  /// In en, this message translates to:
  /// **'Registration URL'**
  String get registrationUrl;

  /// No description provided for @back.
  ///
  /// In en, this message translates to:
  /// **'Back'**
  String get back;

  /// No description provided for @next.
  ///
  /// In en, this message translates to:
  /// **'Next'**
  String get next;

  /// No description provided for @sendRequest.
  ///
  /// In en, this message translates to:
  /// **'Send request'**
  String get sendRequest;

  /// No description provided for @sent.
  ///
  /// In en, this message translates to:
  /// **'Sent'**
  String get sent;

  /// No description provided for @moderationTimeframe.
  ///
  /// In en, this message translates to:
  /// **'You will hear back in 1 to 2 working days'**
  String get moderationTimeframe;

  /// No description provided for @analytics.
  ///
  /// In en, this message translates to:
  /// **'Analytics'**
  String get analytics;

  /// No description provided for @categories.
  ///
  /// In en, this message translates to:
  /// **'Categories'**
  String get categories;

  /// No description provided for @organizers.
  ///
  /// In en, this message translates to:
  /// **'Organizers'**
  String get organizers;

  /// No description provided for @overview.
  ///
  /// In en, this message translates to:
  /// **'Overview'**
  String get overview;

  /// No description provided for @moderationHealth.
  ///
  /// In en, this message translates to:
  /// **'Moderation health'**
  String get moderationHealth;

  /// No description provided for @engagement.
  ///
  /// In en, this message translates to:
  /// **'Engagement'**
  String get engagement;

  /// No description provided for @ratings.
  ///
  /// In en, this message translates to:
  /// **'Ratings'**
  String get ratings;

  /// No description provided for @failedToLoad.
  ///
  /// In en, this message translates to:
  /// **'Failed to load'**
  String get failedToLoad;

  /// No description provided for @nothingYet.
  ///
  /// In en, this message translates to:
  /// **'Nothing here yet'**
  String get nothingYet;

  /// No description provided for @rejected.
  ///
  /// In en, this message translates to:
  /// **'Rejected'**
  String get rejected;

  /// No description provided for @publishedThisWeek.
  ///
  /// In en, this message translates to:
  /// **'Published'**
  String get publishedThisWeek;

  /// No description provided for @upcomingEvents.
  ///
  /// In en, this message translates to:
  /// **'Upcoming'**
  String get upcomingEvents;

  /// No description provided for @avgRating.
  ///
  /// In en, this message translates to:
  /// **'Avg rating'**
  String get avgRating;

  /// No description provided for @totalFavorites.
  ///
  /// In en, this message translates to:
  /// **'Favorites'**
  String get totalFavorites;

  /// No description provided for @registrationClicks.
  ///
  /// In en, this message translates to:
  /// **'Registrations'**
  String get registrationClicks;

  /// No description provided for @eventViews.
  ///
  /// In en, this message translates to:
  /// **'Views'**
  String get eventViews;

  /// No description provided for @approvalRate.
  ///
  /// In en, this message translates to:
  /// **'Approval rate'**
  String get approvalRate;

  /// No description provided for @rejectionRate.
  ///
  /// In en, this message translates to:
  /// **'Rejection rate'**
  String get rejectionRate;

  /// No description provided for @needsChangesRate.
  ///
  /// In en, this message translates to:
  /// **'Needs-changes rate'**
  String get needsChangesRate;

  /// No description provided for @timeToFirstDecision.
  ///
  /// In en, this message translates to:
  /// **'Avg time to first decision'**
  String get timeToFirstDecision;

  /// No description provided for @avgReviewTime.
  ///
  /// In en, this message translates to:
  /// **'Avg review time'**
  String get avgReviewTime;

  /// No description provided for @avgIterations.
  ///
  /// In en, this message translates to:
  /// **'Avg review passes'**
  String get avgIterations;

  /// No description provided for @queueSize.
  ///
  /// In en, this message translates to:
  /// **'Queue size'**
  String get queueSize;

  /// No description provided for @shares.
  ///
  /// In en, this message translates to:
  /// **'Shares'**
  String get shares;

  /// No description provided for @reminders.
  ///
  /// In en, this message translates to:
  /// **'Reminders'**
  String get reminders;

  /// No description provided for @viewsOverTime.
  ///
  /// In en, this message translates to:
  /// **'Views over time'**
  String get viewsOverTime;

  /// No description provided for @mostViewed.
  ///
  /// In en, this message translates to:
  /// **'Most viewed'**
  String get mostViewed;

  /// No description provided for @topRated.
  ///
  /// In en, this message translates to:
  /// **'Top rated'**
  String get topRated;

  /// No description provided for @zeroReviews.
  ///
  /// In en, this message translates to:
  /// **'Events with no reviews'**
  String get zeroReviews;

  /// No description provided for @period.
  ///
  /// In en, this message translates to:
  /// **'Period'**
  String get period;

  /// No description provided for @last7Days.
  ///
  /// In en, this message translates to:
  /// **'Last 7 days'**
  String get last7Days;

  /// No description provided for @last30Days.
  ///
  /// In en, this message translates to:
  /// **'Last 30 days'**
  String get last30Days;

  /// No description provided for @last90Days.
  ///
  /// In en, this message translates to:
  /// **'Last 90 days'**
  String get last90Days;

  /// No description provided for @thisMonth.
  ///
  /// In en, this message translates to:
  /// **'This month'**
  String get thisMonth;

  /// No description provided for @thisYear.
  ///
  /// In en, this message translates to:
  /// **'This year'**
  String get thisYear;

  /// No description provided for @allTime.
  ///
  /// In en, this message translates to:
  /// **'All time'**
  String get allTime;

  /// No description provided for @customRange.
  ///
  /// In en, this message translates to:
  /// **'Custom range'**
  String get customRange;

  /// No description provided for @custom.
  ///
  /// In en, this message translates to:
  /// **'Custom'**
  String get custom;

  /// No description provided for @apply.
  ///
  /// In en, this message translates to:
  /// **'Apply'**
  String get apply;

  /// No description provided for @allEvents.
  ///
  /// In en, this message translates to:
  /// **'All events'**
  String get allEvents;

  /// No description provided for @allCategories.
  ///
  /// In en, this message translates to:
  /// **'All categories'**
  String get allCategories;

  /// No description provided for @allOrganizers.
  ///
  /// In en, this message translates to:
  /// **'All organizers'**
  String get allOrganizers;

  /// No description provided for @showAll.
  ///
  /// In en, this message translates to:
  /// **'Show all'**
  String get showAll;

  /// No description provided for @noActivityInPeriod.
  ///
  /// In en, this message translates to:
  /// **'No activity in this period'**
  String get noActivityInPeriod;

  /// No description provided for @submittedAction.
  ///
  /// In en, this message translates to:
  /// **'Submitted'**
  String get submittedAction;

  /// No description provided for @restoredAction.
  ///
  /// In en, this message translates to:
  /// **'Restored'**
  String get restoredAction;

  /// No description provided for @editedAction.
  ///
  /// In en, this message translates to:
  /// **'Edited'**
  String get editedAction;

  /// No description provided for @totalReviewTime.
  ///
  /// In en, this message translates to:
  /// **'Total review time'**
  String get totalReviewTime;

  /// No description provided for @reviewIterations.
  ///
  /// In en, this message translates to:
  /// **'Review iterations'**
  String get reviewIterations;

  /// No description provided for @needsChangesCount.
  ///
  /// In en, this message translates to:
  /// **'Changes requested'**
  String get needsChangesCount;

  /// No description provided for @resubmissionCount.
  ///
  /// In en, this message translates to:
  /// **'Resubmissions'**
  String get resubmissionCount;

  /// No description provided for @moderationTimeline.
  ///
  /// In en, this message translates to:
  /// **'Timeline'**
  String get moderationTimeline;

  /// No description provided for @viewReviews.
  ///
  /// In en, this message translates to:
  /// **'View reviews'**
  String get viewReviews;

  /// No description provided for @allReviews.
  ///
  /// In en, this message translates to:
  /// **'All reviews'**
  String get allReviews;

  /// No description provided for @noReviewsYet.
  ///
  /// In en, this message translates to:
  /// **'No reviews yet'**
  String get noReviewsYet;

  /// No description provided for @selectEvent.
  ///
  /// In en, this message translates to:
  /// **'Select event'**
  String get selectEvent;

  /// No description provided for @searchEvents.
  ///
  /// In en, this message translates to:
  /// **'Search events'**
  String get searchEvents;

  /// No description provided for @noEventsFound.
  ///
  /// In en, this message translates to:
  /// **'No events found'**
  String get noEventsFound;

  /// No description provided for @approvedLabel.
  ///
  /// In en, this message translates to:
  /// **'Approved'**
  String get approvedLabel;

  /// No description provided for @pendingLabel.
  ///
  /// In en, this message translates to:
  /// **'Under review'**
  String get pendingLabel;

  /// No description provided for @needsChangesLabel.
  ///
  /// In en, this message translates to:
  /// **'Needs edits'**
  String get needsChangesLabel;

  /// No description provided for @rejectedLabel.
  ///
  /// In en, this message translates to:
  /// **'Rejected'**
  String get rejectedLabel;

  /// No description provided for @cancelledLabel.
  ///
  /// In en, this message translates to:
  /// **'Cancelled'**
  String get cancelledLabel;

  /// No description provided for @archivedLabel.
  ///
  /// In en, this message translates to:
  /// **'Archived'**
  String get archivedLabel;

  /// No description provided for @resubmitted.
  ///
  /// In en, this message translates to:
  /// **'In review'**
  String get resubmitted;

  /// No description provided for @organizer.
  ///
  /// In en, this message translates to:
  /// **'Organizer'**
  String get organizer;

  /// No description provided for @requests.
  ///
  /// In en, this message translates to:
  /// **'Requests'**
  String get requests;

  /// No description provided for @noRequestsUnderReview.
  ///
  /// In en, this message translates to:
  /// **'No requests under review'**
  String get noRequestsUnderReview;

  /// No description provided for @search.
  ///
  /// In en, this message translates to:
  /// **'Search'**
  String get search;

  /// No description provided for @today.
  ///
  /// In en, this message translates to:
  /// **'Today'**
  String get today;

  /// No description provided for @endTime.
  ///
  /// In en, this message translates to:
  /// **'End time'**
  String get endTime;

  /// No description provided for @offlineShowingCached.
  ///
  /// In en, this message translates to:
  /// **'Offline. Showing saved data.'**
  String get offlineShowingCached;

  /// No description provided for @approve.
  ///
  /// In en, this message translates to:
  /// **'Approve'**
  String get approve;

  /// No description provided for @edits.
  ///
  /// In en, this message translates to:
  /// **'Edits'**
  String get edits;

  /// No description provided for @reject.
  ///
  /// In en, this message translates to:
  /// **'Reject'**
  String get reject;

  /// No description provided for @comment.
  ///
  /// In en, this message translates to:
  /// **'Comment'**
  String get comment;

  /// No description provided for @cancel.
  ///
  /// In en, this message translates to:
  /// **'Cancel'**
  String get cancel;

  /// No description provided for @close.
  ///
  /// In en, this message translates to:
  /// **'Close'**
  String get close;

  /// No description provided for @location.
  ///
  /// In en, this message translates to:
  /// **'Location'**
  String get location;

  /// No description provided for @nothingFound.
  ///
  /// In en, this message translates to:
  /// **'Nothing found'**
  String get nothingFound;

  /// No description provided for @calendar.
  ///
  /// In en, this message translates to:
  /// **'Calendar'**
  String get calendar;

  /// No description provided for @showRejected.
  ///
  /// In en, this message translates to:
  /// **'Show rejected requests'**
  String get showRejected;

  /// No description provided for @sessionEndedTitle.
  ///
  /// In en, this message translates to:
  /// **'Signed out of Events'**
  String get sessionEndedTitle;

  /// No description provided for @sessionEndedBody.
  ///
  /// In en, this message translates to:
  /// **'Your NUmer session has ended. Go back and open Events again.'**
  String get sessionEndedBody;

  /// No description provided for @networkUnavailableTitle.
  ///
  /// In en, this message translates to:
  /// **'No connection'**
  String get networkUnavailableTitle;

  /// No description provided for @eventsUnavailableTitle.
  ///
  /// In en, this message translates to:
  /// **'Events unavailable'**
  String get eventsUnavailableTitle;

  /// No description provided for @eventsAccessDeniedTitle.
  ///
  /// In en, this message translates to:
  /// **'Access denied'**
  String get eventsAccessDeniedTitle;

  /// No description provided for @eventsAccessDenied.
  ///
  /// In en, this message translates to:
  /// **'Your account can’t access Events.'**
  String get eventsAccessDenied;

  /// No description provided for @startFailed.
  ///
  /// In en, this message translates to:
  /// **'Events could not start. Try again.'**
  String get startFailed;

  /// No description provided for @sessionRequiredTitle.
  ///
  /// In en, this message translates to:
  /// **'Session required'**
  String get sessionRequiredTitle;

  /// No description provided for @developmentAccountUnavailable.
  ///
  /// In en, this message translates to:
  /// **'The development account is not available right now.'**
  String get developmentAccountUnavailable;

  /// No description provided for @authenticationRequired.
  ///
  /// In en, this message translates to:
  /// **'Authentication required. Open Events from NUmer to continue.'**
  String get authenticationRequired;

  /// No description provided for @retryDevelopmentSignIn.
  ///
  /// In en, this message translates to:
  /// **'Retry development sign-in'**
  String get retryDevelopmentSignIn;

  /// No description provided for @developmentSignInFailed.
  ///
  /// In en, this message translates to:
  /// **'Development account sign-in failed.'**
  String get developmentSignInFailed;

  /// No description provided for @periodFrom.
  ///
  /// In en, this message translates to:
  /// **'From'**
  String get periodFrom;

  /// No description provided for @periodTo.
  ///
  /// In en, this message translates to:
  /// **'To'**
  String get periodTo;

  /// No description provided for @cancelEvent.
  ///
  /// In en, this message translates to:
  /// **'Cancel event'**
  String get cancelEvent;

  /// No description provided for @deleteEvent.
  ///
  /// In en, this message translates to:
  /// **'Delete event'**
  String get deleteEvent;

  /// No description provided for @registration.
  ///
  /// In en, this message translates to:
  /// **'Registration'**
  String get registration;

  /// No description provided for @approveEventTitle.
  ///
  /// In en, this message translates to:
  /// **'Approve event?'**
  String get approveEventTitle;

  /// No description provided for @approveEventDescription.
  ///
  /// In en, this message translates to:
  /// **'The event will be published and the organiser notified.'**
  String get approveEventDescription;

  /// No description provided for @rejectEventTitle.
  ///
  /// In en, this message translates to:
  /// **'Reject event?'**
  String get rejectEventTitle;

  /// No description provided for @rejectEventDescription.
  ///
  /// In en, this message translates to:
  /// **'The organiser will be notified that the request was declined.'**
  String get rejectEventDescription;

  /// No description provided for @requestChangesTitle.
  ///
  /// In en, this message translates to:
  /// **'Request changes?'**
  String get requestChangesTitle;

  /// No description provided for @requestChangesDescription.
  ///
  /// In en, this message translates to:
  /// **'Add a comment explaining what needs to be fixed.'**
  String get requestChangesDescription;

  /// No description provided for @requestChanges.
  ///
  /// In en, this message translates to:
  /// **'Request changes'**
  String get requestChanges;

  /// No description provided for @deleteEventTitle.
  ///
  /// In en, this message translates to:
  /// **'Delete event?'**
  String get deleteEventTitle;

  /// No description provided for @deleteAction.
  ///
  /// In en, this message translates to:
  /// **'Delete'**
  String get deleteAction;

  /// No description provided for @continueAction.
  ///
  /// In en, this message translates to:
  /// **'Continue'**
  String get continueAction;

  /// No description provided for @submitEvent.
  ///
  /// In en, this message translates to:
  /// **'Submit event'**
  String get submitEvent;

  /// No description provided for @clearAll.
  ///
  /// In en, this message translates to:
  /// **'Clear all'**
  String get clearAll;

  /// No description provided for @available.
  ///
  /// In en, this message translates to:
  /// **'Available'**
  String get available;

  /// No description provided for @fieldTooLong.
  ///
  /// In en, this message translates to:
  /// **'{field} must be {max, plural, one{{max} character} other{{max} characters}} or fewer.'**
  String fieldTooLong(String field, int max);

  /// No description provided for @fieldUnsupportedCharacters.
  ///
  /// In en, this message translates to:
  /// **'{field} contains unsupported characters.'**
  String fieldUnsupportedCharacters(String field);

  /// No description provided for @eventDateInPast.
  ///
  /// In en, this message translates to:
  /// **'Event date cannot be in the past.'**
  String get eventDateInPast;

  /// No description provided for @startTimeNotLater.
  ///
  /// In en, this message translates to:
  /// **'Start time must be later than the current time.'**
  String get startTimeNotLater;

  /// No description provided for @endTimeNotAfterStart.
  ///
  /// In en, this message translates to:
  /// **'End time must be after the start, or by 06:00 the next morning.'**
  String get endTimeNotAfterStart;

  /// No description provided for @invalidUrl.
  ///
  /// In en, this message translates to:
  /// **'Please enter a valid URL.'**
  String get invalidUrl;

  /// No description provided for @peakSummary.
  ///
  /// In en, this message translates to:
  /// **'Peak: {count}, {date}'**
  String peakSummary(int count, String date);

  /// No description provided for @eventCount.
  ///
  /// In en, this message translates to:
  /// **'{count, plural, one{{count} event} other{{count} events}}'**
  String eventCount(int count);

  /// No description provided for @viewCount.
  ///
  /// In en, this message translates to:
  /// **'{count, plural, one{{count} view} other{{count} views}}'**
  String viewCount(int count);

  /// No description provided for @reviewCount.
  ///
  /// In en, this message translates to:
  /// **'{count, plural, one{{count} review} other{{count} reviews}}'**
  String reviewCount(int count);

  /// No description provided for @durationSeconds.
  ///
  /// In en, this message translates to:
  /// **'{value} s'**
  String durationSeconds(String value);

  /// No description provided for @durationMinutes.
  ///
  /// In en, this message translates to:
  /// **'{value} min'**
  String durationMinutes(String value);

  /// No description provided for @durationHours.
  ///
  /// In en, this message translates to:
  /// **'{value} h'**
  String durationHours(String value);

  /// No description provided for @durationDays.
  ///
  /// In en, this message translates to:
  /// **'{value} d'**
  String durationDays(String value);

  /// No description provided for @compactThousands.
  ///
  /// In en, this message translates to:
  /// **'{value}k'**
  String compactThousands(String value);

  /// No description provided for @compactMillions.
  ///
  /// In en, this message translates to:
  /// **'{value}M'**
  String compactMillions(String value);

  /// No description provided for @approvalShare.
  ///
  /// In en, this message translates to:
  /// **'{percent}% approved'**
  String approvalShare(String percent);

  /// No description provided for @reminderFailed.
  ///
  /// In en, this message translates to:
  /// **'Could not be saved. Try again.'**
  String get reminderFailed;

  /// No description provided for @addToGroupTitle.
  ///
  /// In en, this message translates to:
  /// **'Add to a group'**
  String get addToGroupTitle;

  /// No description provided for @addToGroupIntro.
  ///
  /// In en, this message translates to:
  /// **'Add the NU Events bot to a Telegram group and it posts university events there. You set it up in the group, not in NUmer.'**
  String get addToGroupIntro;

  /// No description provided for @addToGroupDoesTitle.
  ///
  /// In en, this message translates to:
  /// **'What it does'**
  String get addToGroupDoesTitle;

  /// No description provided for @addToGroupPosts.
  ///
  /// In en, this message translates to:
  /// **'Posts new events'**
  String get addToGroupPosts;

  /// No description provided for @addToGroupPostsDetail.
  ///
  /// In en, this message translates to:
  /// **'From the categories the group follows'**
  String get addToGroupPostsDetail;

  /// No description provided for @addToGroupDashboard.
  ///
  /// In en, this message translates to:
  /// **'Keeps a pinned dashboard'**
  String get addToGroupDashboard;

  /// No description provided for @addToGroupDashboardDetail.
  ///
  /// In en, this message translates to:
  /// **'Upcoming events, updated on its own'**
  String get addToGroupDashboardDetail;

  /// No description provided for @addToGroupSettings.
  ///
  /// In en, this message translates to:
  /// **'Admins set it up in the group'**
  String get addToGroupSettings;

  /// No description provided for @addToGroupSettingsDetail.
  ///
  /// In en, this message translates to:
  /// **'With buttons in the chat'**
  String get addToGroupSettingsDetail;

  /// No description provided for @addToGroupSeesTitle.
  ///
  /// In en, this message translates to:
  /// **'What it can see'**
  String get addToGroupSeesTitle;

  /// No description provided for @addToGroupCommands.
  ///
  /// In en, this message translates to:
  /// **'Acts only on its own commands and buttons'**
  String get addToGroupCommands;

  /// No description provided for @addToGroupMessages.
  ///
  /// In en, this message translates to:
  /// **'Does not read or store what members write'**
  String get addToGroupMessages;

  /// No description provided for @addToGroupSeesNote.
  ///
  /// In en, this message translates to:
  /// **'Telegram sends group messages to admin bots. The bot only notes when the group was last active. It saves the Telegram ID, name, username and language of anyone who adds it or uses its group commands, such as /settings or /dashboard.'**
  String get addToGroupSeesNote;

  /// No description provided for @addToGroupRightsTitle.
  ///
  /// In en, this message translates to:
  /// **'Admin rights it asks for'**
  String get addToGroupRightsTitle;

  /// No description provided for @addToGroupDelete.
  ///
  /// In en, this message translates to:
  /// **'Delete messages'**
  String get addToGroupDelete;

  /// No description provided for @addToGroupDeleteDetail.
  ///
  /// In en, this message translates to:
  /// **'Removes setup commands and old dashboards'**
  String get addToGroupDeleteDetail;

  /// No description provided for @addToGroupPin.
  ///
  /// In en, this message translates to:
  /// **'Pin messages'**
  String get addToGroupPin;

  /// No description provided for @addToGroupPinDetail.
  ///
  /// In en, this message translates to:
  /// **'Pins the dashboard, optional'**
  String get addToGroupPinDetail;

  /// No description provided for @addToGroupRightsNote.
  ///
  /// In en, this message translates to:
  /// **'It asks for no other rights. You can turn any right off when you add it.'**
  String get addToGroupRightsNote;

  /// No description provided for @addToGroupRemoveTitle.
  ///
  /// In en, this message translates to:
  /// **'How to remove it'**
  String get addToGroupRemoveTitle;

  /// No description provided for @addToGroupRemoveNote.
  ///
  /// In en, this message translates to:
  /// **'Open the group info, find NU Events in Members and remove it. The bot deletes the group\'s settings when it leaves.'**
  String get addToGroupRemoveNote;

  /// No description provided for @addToGroupAction.
  ///
  /// In en, this message translates to:
  /// **'Add to a group'**
  String get addToGroupAction;

  /// No description provided for @addToGroupFailed.
  ///
  /// In en, this message translates to:
  /// **'Could not open Telegram. Try again.'**
  String get addToGroupFailed;

  /// No description provided for @tomorrow.
  ///
  /// In en, this message translates to:
  /// **'Tomorrow'**
  String get tomorrow;

  /// No description provided for @dayWithEvents.
  ///
  /// In en, this message translates to:
  /// **'{day}, has events'**
  String dayWithEvents(String day);

  /// No description provided for @nothing.
  ///
  /// In en, this message translates to:
  /// **'Nothing'**
  String get nothing;

  /// No description provided for @past.
  ///
  /// In en, this message translates to:
  /// **'Past'**
  String get past;

  /// No description provided for @pastEvents.
  ///
  /// In en, this message translates to:
  /// **'Past events'**
  String get pastEvents;

  /// No description provided for @myEvents.
  ///
  /// In en, this message translates to:
  /// **'My events'**
  String get myEvents;

  /// No description provided for @all.
  ///
  /// In en, this message translates to:
  /// **'All'**
  String get all;

  /// No description provided for @searchHint.
  ///
  /// In en, this message translates to:
  /// **'Event, club or place'**
  String get searchHint;

  /// No description provided for @register.
  ///
  /// In en, this message translates to:
  /// **'Register'**
  String get register;

  /// No description provided for @reviewEvent.
  ///
  /// In en, this message translates to:
  /// **'Review event'**
  String get reviewEvent;

  /// No description provided for @deletePublishedBody.
  ///
  /// In en, this message translates to:
  /// **'People will no longer see it. Their reminders and reviews go too.'**
  String get deletePublishedBody;

  /// No description provided for @name.
  ///
  /// In en, this message translates to:
  /// **'Name'**
  String get name;

  /// No description provided for @about.
  ///
  /// In en, this message translates to:
  /// **'About'**
  String get about;

  /// No description provided for @organizerHint.
  ///
  /// In en, this message translates to:
  /// **'Club or organizer'**
  String get organizerHint;

  /// No description provided for @cover.
  ///
  /// In en, this message translates to:
  /// **'Cover'**
  String get cover;

  /// No description provided for @whenAndWhere.
  ///
  /// In en, this message translates to:
  /// **'When and where'**
  String get whenAndWhere;

  /// No description provided for @ifNeeded.
  ///
  /// In en, this message translates to:
  /// **'If needed'**
  String get ifNeeded;

  /// No description provided for @starts.
  ///
  /// In en, this message translates to:
  /// **'Starts'**
  String get starts;

  /// No description provided for @ends.
  ///
  /// In en, this message translates to:
  /// **'Ends'**
  String get ends;

  /// No description provided for @choose.
  ///
  /// In en, this message translates to:
  /// **'Choose'**
  String get choose;

  /// No description provided for @hours.
  ///
  /// In en, this message translates to:
  /// **'Hours'**
  String get hours;

  /// No description provided for @minutes.
  ///
  /// In en, this message translates to:
  /// **'Minutes'**
  String get minutes;

  /// No description provided for @startOver.
  ///
  /// In en, this message translates to:
  /// **'Start over'**
  String get startOver;

  /// No description provided for @registrationLink.
  ///
  /// In en, this message translates to:
  /// **'Registration link'**
  String get registrationLink;

  /// No description provided for @placeTaken.
  ///
  /// In en, this message translates to:
  /// **'\"{title}\" is there at {time}. Choose another time or place.'**
  String placeTaken(String title, String time);

  /// No description provided for @goToEvent.
  ///
  /// In en, this message translates to:
  /// **'I\'m going'**
  String get goToEvent;

  /// No description provided for @going.
  ///
  /// In en, this message translates to:
  /// **'Going'**
  String get going;

  /// No description provided for @telegram.
  ///
  /// In en, this message translates to:
  /// **'Telegram'**
  String get telegram;

  /// No description provided for @linkTelegram.
  ///
  /// In en, this message translates to:
  /// **'Link Telegram'**
  String get linkTelegram;

  /// No description provided for @telegramLinkBody.
  ///
  /// In en, this message translates to:
  /// **'See the events and requests you made in the Telegram bot here too.'**
  String get telegramLinkBody;

  /// No description provided for @telegramIsLinked.
  ///
  /// In en, this message translates to:
  /// **'Your Telegram account is linked. Your events are the same here and in the bot.'**
  String get telegramIsLinked;

  /// No description provided for @unlink.
  ///
  /// In en, this message translates to:
  /// **'Unlink'**
  String get unlink;

  /// No description provided for @unlinkTelegramTitle.
  ///
  /// In en, this message translates to:
  /// **'Unlink Telegram?'**
  String get unlinkTelegramTitle;

  /// No description provided for @unlinkTelegramBody.
  ///
  /// In en, this message translates to:
  /// **'All events stay with your Telegram account, and My events starts empty here.'**
  String get unlinkTelegramBody;

  /// No description provided for @unlinkUnavailable.
  ///
  /// In en, this message translates to:
  /// **'Unlinking is not available yet. Try again later.'**
  String get unlinkUnavailable;

  /// No description provided for @remindersFrom.
  ///
  /// In en, this message translates to:
  /// **'Reminders from'**
  String get remindersFrom;

  /// No description provided for @numer.
  ///
  /// In en, this message translates to:
  /// **'NUmer'**
  String get numer;

  /// No description provided for @placeTakenThen.
  ///
  /// In en, this message translates to:
  /// **'Another event is there at this time.'**
  String get placeTakenThen;

  /// No description provided for @changedMeanwhile.
  ///
  /// In en, this message translates to:
  /// **'It has changed meanwhile. Look at it again.'**
  String get changedMeanwhile;

  /// No description provided for @eventIsOver.
  ///
  /// In en, this message translates to:
  /// **'This event is over.'**
  String get eventIsOver;

  /// No description provided for @coverLost.
  ///
  /// In en, this message translates to:
  /// **'The cover did not arrive. Choose it again.'**
  String get coverLost;

  /// No description provided for @coverTooLarge.
  ///
  /// In en, this message translates to:
  /// **'The cover is too large. Choose a smaller one.'**
  String get coverTooLarge;

  /// No description provided for @alreadySent.
  ///
  /// In en, this message translates to:
  /// **'This request was already sent.'**
  String get alreadySent;

  /// No description provided for @noLongerPossible.
  ///
  /// In en, this message translates to:
  /// **'This is no longer possible.'**
  String get noLongerPossible;

  /// No description provided for @beingDecided.
  ///
  /// In en, this message translates to:
  /// **'A coordinator is deciding on it now. Try again in a minute.'**
  String get beingDecided;

  /// No description provided for @categoryGone.
  ///
  /// In en, this message translates to:
  /// **'This category is gone. Choose another one.'**
  String get categoryGone;

  /// No description provided for @accountSuspended.
  ///
  /// In en, this message translates to:
  /// **'Your account is suspended in Events.'**
  String get accountSuspended;

  /// No description provided for @emailNotConfirmed.
  ///
  /// In en, this message translates to:
  /// **'Confirm your email first.'**
  String get emailNotConfirmed;

  /// No description provided for @tooManyTries.
  ///
  /// In en, this message translates to:
  /// **'Too many tries. Wait a little.'**
  String get tooManyTries;

  /// No description provided for @checkWhatYouEntered.
  ///
  /// In en, this message translates to:
  /// **'Something is filled in wrong. Check it.'**
  String get checkWhatYouEntered;

  /// No description provided for @categoryComputerScience.
  ///
  /// In en, this message translates to:
  /// **'Computer Science'**
  String get categoryComputerScience;

  /// No description provided for @categoryBusiness.
  ///
  /// In en, this message translates to:
  /// **'Business'**
  String get categoryBusiness;

  /// No description provided for @categoryEngineering.
  ///
  /// In en, this message translates to:
  /// **'Engineering'**
  String get categoryEngineering;

  /// No description provided for @categoryDesign.
  ///
  /// In en, this message translates to:
  /// **'Design'**
  String get categoryDesign;

  /// No description provided for @categoryCareer.
  ///
  /// In en, this message translates to:
  /// **'Career'**
  String get categoryCareer;

  /// No description provided for @categoryHackathons.
  ///
  /// In en, this message translates to:
  /// **'Hackathons'**
  String get categoryHackathons;

  /// No description provided for @categoryWorkshops.
  ///
  /// In en, this message translates to:
  /// **'Workshops'**
  String get categoryWorkshops;

  /// No description provided for @categorySport.
  ///
  /// In en, this message translates to:
  /// **'Sport'**
  String get categorySport;

  /// No description provided for @categoryVolunteering.
  ///
  /// In en, this message translates to:
  /// **'Volunteering'**
  String get categoryVolunteering;

  /// No description provided for @categoryEntertainment.
  ///
  /// In en, this message translates to:
  /// **'Entertainment'**
  String get categoryEntertainment;

  /// No description provided for @categoryClubEvents.
  ///
  /// In en, this message translates to:
  /// **'Club Events'**
  String get categoryClubEvents;

  /// No description provided for @nextDay.
  ///
  /// In en, this message translates to:
  /// **'{time}, next day'**
  String nextDay(String time);

  /// No description provided for @hasNews.
  ///
  /// In en, this message translates to:
  /// **'{label}, new'**
  String hasNews(String label);
}

class _EventsLocalizationsDelegate
    extends LocalizationsDelegate<EventsLocalizations> {
  const _EventsLocalizationsDelegate();

  @override
  Future<EventsLocalizations> load(Locale locale) {
    return SynchronousFuture<EventsLocalizations>(
      lookupEventsLocalizations(locale),
    );
  }

  @override
  bool isSupported(Locale locale) =>
      <String>['en', 'kk', 'ru'].contains(locale.languageCode);

  @override
  bool shouldReload(_EventsLocalizationsDelegate old) => false;
}

EventsLocalizations lookupEventsLocalizations(Locale locale) {
  // Lookup logic when only language code is specified.
  switch (locale.languageCode) {
    case 'en':
      return EventsLocalizationsEn();
    case 'kk':
      return EventsLocalizationsKk();
    case 'ru':
      return EventsLocalizationsRu();
  }

  throw FlutterError(
    'EventsLocalizations.delegate failed to load unsupported locale "$locale". This is likely '
    'an issue with the localizations generation tool. Please file an issue '
    'on GitHub with a reproducible sample app and the gen-l10n configuration '
    'that was used.',
  );
}
