# aurora-api
Scripts for ingesting and updating repository records via the dspace api. Written with Claude Sonnet 5 through 5.5 Medium. Still a work in progress.

## Required 

Visual Code Studio or similar program installed on your desktop 

Aurora-API folder, containing: 

    inspect_submission_structure.py 

    dspace_auth.py 

    csv_ingest_loop.py 

    author_matching.py 

    ingest_records.py 

    requirements.txt 

CSV of records in UTF8 format structured for DSpace ingest. 

## Description of python scripts 

### inspect_submission_structure.py 

Not part of the workflow, except for the fact that functions that make the workflow work live in this script. This purpose of this script was used to test and map how the submission form is structured. It may be useful for trouble shooting any errors that arise in the future, especially if the submission form changes. 

### dspace_auth.py 

This script kicks of the workflow. It allows you to specify the base url (for example, the URL to the dev instance or the production instance) and enter your login credentials so that you can proceed with the API ingest. 

### csv_ingest_loop.py 

This script holds all the major functions of the workflow. It calls on other scripts (author_matching.py and ingest_records.py) to complete the workflow actions. It maps the fields of the CSV upload spreadsheet to the submission form, creates empty workspace items, and checks for validation errors. 

### author_matching.py 

This script is called on by csv_ingest_loop.py to carry out the matching process between any UUIDs provided in the author_UUIDs column and the authors listed in dc.contributor.author field. It looks at the UUID, calls the record details for that UUID from Aurora (including the given and last name and name variants) and then loops through the dc.contributor.author field looking for a match. 

Family name must match exactly (not case sensitive), and given name must match or be compatible initials. Ambiguous or unmatched authors are left unlinked. 

### ingest_records.py 

This script is called on by csv_ingest_loop.py to loop through the lines in the CSV being ingested and create records one by one. It mimics the manual submission form’s author lookup process by preserving author order while mixing plain text authors and relationship-linked (person entity) authors. 

### requirements.txt 

This file holds a list of dependencies for the virtual environment you will operate in. It’s only necessary if this is the first time you have installed VSCode and run this workflow. 

## Workflow 

### Prepare upload spreadsheet 

The spreadsheet must be a CSV in UTF8 format. UTF8 preserves special characters, like accented vowels in an author’s name, that are lost when a spreadsheet is saved as XLSX or CSV without UTF8. 

The heading rows must match the fields used in Aurora exactly. When a field holds more than one entry (for example, multiple authors in dc.contributor.author), the values must be separated by a double pipe, i.e. ||. 

The first column header should be collection-id, and this field should contain the handle ID for the collection the records are to be added to. 

The final column header should be author_UUIDs, and this field should hold the UUIDs of any authors the user wants correctly mapped into the author list for the record.  

### Add spreadsheet to the Aurora-API folder 

Copy the CSV into the Aurora-API folder 

### Open Visual Studio Code and log into DSpace 

If this is first time you have installed VSCode and run this workflow, start by typing: 

pip install -r requirements.txt 

Otherwise, continue below. 

In the terminal window, type: 

python -i dspace_auth.py 

You will then be prompted for your email. After typing in your email and clicking enter, you will be asked to enter your password. This must be your password to the DSpace instance. If you have SSO enabled, you must still have a password set directly on your DSpace account. Your SSO password will not let you access the API. 

Because the script uses getpass to hide your password, it will not look like anything is being typed as you enter your password. It is working. Type your password and hit enter. 

Note that only an Admin level DSpace account has the necessary permissions to ingest records via the API. 

### Start the workflow calls 

Once you are logged in, type: 

from csv_ingest_loop import deposit, submit_all, export_results 

Next, type: 

deposit(“document-name.csv”) 

Replace document-name with the name of your CSV. You will see text being generated in the terminal window as the csv_ingest_loop runs through the author_matching script and maps the fields in the CSV to the submission form and prepares the records for ingest. 

Once this process is done, you may take one of two actions.  

### Check the status of the records to be imported. 

This step is optional but recommended. Type: 

export_results() 

A new CSV will appear in the Aurora-API-Ingest folder called deposit_results.csv. You can review the status of each record and identify any errors that you may wish to correct before you proceed with the ingest, or records you want to flag for correction after the API ingest. 

### Import the records. 

Type: 

submit_all() 

This will submit all the records to the workflow for the collection to which they are being added. Records that were not created successfully in the previous steps due to metadata errors will be skipped. 

### Log out 

End your session by typing: 

logout() 

Note that if you leave the session idle for too long your token may expire and you will not be able to logout. This is okay—it’s similar to being automatically logged out of DSpace after a period of inactivity. 